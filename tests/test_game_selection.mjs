import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const ts = require("typescript");

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const tsPath = path.resolve(__dirname, "../src/utils/gameSelection.ts");
const tsSource = fs.readFileSync(tsPath, "utf8");

const { outputText } = ts.transpileModule(tsSource, {
  compilerOptions: {
    module: ts.ModuleKind.ESNext,
    target: ts.ScriptTarget.ES2022,
  },
});

const moduleUrl = `data:text/javascript;base64,${Buffer.from(outputText, "utf8").toString("base64")}`;
const {
  commitInspectedGame,
  getGameSelectionState,
  getRememberedExeDir,
  getSelectionEpoch,
  recordExeDirOverride,
  recordManualGameSelection,
  recordProxyDllChoice,
  resetGameSelectionStoreForTests,
  resolveProxyDllForGame,
  resolveTargetGame,
  setCachedGamesList,
} = await import(moduleUrl);

function makeGame(appId, name, overrides = {}) {
  return {
    app_id: appId,
    name,
    install_dir: `/games/${name}`,
    exe_dir: `/games/${name}`,
    exe_candidates: [`/games/${name}`],
    is_non_steam: appId >= 0x80000000,
    launch_options: "",
    installed_way: null,
    proxy_dll: null,
    detected_upscalers: { dlss: false, fsr31: false, xess: false, fsr2: false },
    fsr31_targets: [],
    anti_cheat: [],
    ...overrides,
  };
}

// 1. Manual selection persists across simulated remounts instead of snapping back to games[0]
resetGameSelectionStoreForTests();
const games = [
  makeGame(100, "First Game"),
  makeGame(200, "Red Dead Redemption 2", { preferred_proxy_dll: "winmm.dll" }),
  makeGame(0x80001234, "Non-Steam Shortcut"),
];
setCachedGamesList(games);

const initialTarget = resolveTargetGame({ games, persistedAppId: null, runningAppId: null });
assert.equal(initialTarget.app_id, 100);

const manual = recordManualGameSelection(200);
assert.equal(manual.optimisticGame?.app_id, 200);
assert.equal(getGameSelectionState().selectedAppId, 200);

// Test preferred_proxy_dll for RDR2 when not yet installed ("winmm.dll" default)
const rdr2Game = games.find((g) => g.app_id === 200);
assert.equal(resolveProxyDllForGame(rdr2Game), "winmm.dll");

recordProxyDllChoice(200, "winmm.dll");
assert.equal(resolveProxyDllForGame(rdr2Game), "winmm.dll");

const afterRemount = resolveTargetGame({ games, persistedAppId: null, runningAppId: null });
assert.equal(afterRemount.app_id, 200);

// 2. Cold-start restoration from backend persistedAppId
resetGameSelectionStoreForTests();
setCachedGamesList(games);
const restored = resolveTargetGame({ games, persistedAppId: 200, runningAppId: null });
assert.equal(restored.app_id, 200);

// 3. Epoch race guard when manual selection happens mid-load
resetGameSelectionStoreForTests();
const loadStartEpoch = getSelectionEpoch();
const midLoadPick = recordManualGameSelection(200);
assert.notEqual(midLoadPick.epoch, loadStartEpoch);
assert.notEqual(getSelectionEpoch(), loadStartEpoch);

// 4. Running game auto-selects once on launch, but does not override subsequent manual pick
resetGameSelectionStoreForTests();
setCachedGamesList(games);
const autoSelected = resolveTargetGame({ games, persistedAppId: null, runningAppId: 100 });
assert.equal(autoSelected.app_id, 100);

recordManualGameSelection(200);
const afterManualWhileSameRunning = resolveTargetGame({
  games,
  persistedAppId: null,
  runningAppId: 100,
});
assert.equal(afterManualWhileSameRunning.app_id, 200);

// Switching to a different running game auto-selects the newly launched game
const newlyLaunched = resolveTargetGame({
  games,
  persistedAppId: null,
  runningAppId: 0x80001234,
});
assert.equal(newlyLaunched.app_id, 0x80001234);

// 5. Unsigned 32-bit Non-Steam shortcut ID + per-game ProxyDllName & exeDir retention
recordExeDirOverride(0x80001234, "/games/Non-Steam Shortcut/Binaries/Win64");
assert.equal(getRememberedExeDir(0x80001234), "/games/Non-Steam Shortcut/Binaries/Win64");

recordProxyDllChoice(0x80001234, "winmm.dll");
const inspectedShortcut = makeGame(0x80001234, "Non-Steam Shortcut", {
  installed_way: null,
  proxy_dll: null,
});
const updatedList = commitInspectedGame(inspectedShortcut);
assert.equal(updatedList.find((g) => g.app_id === 0x80001234)?.app_id, 0x80001234);
assert.equal(resolveProxyDllForGame(inspectedShortcut), "winmm.dll");

const installedShortcut = makeGame(0x80001234, "Non-Steam Shortcut", {
  installed_way: "scaler",
  proxy_dll: "version.dll",
});
assert.equal(resolveProxyDllForGame(installedShortcut), "version.dll");

console.log("test_game_selection.mjs: all assertions passed");
