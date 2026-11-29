import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const ts = require("typescript");

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const tsPath = path.resolve(__dirname, "../src/utils/launchOptions.ts");
const tsSource = fs.readFileSync(tsPath, "utf8");

const { outputText } = ts.transpileModule(tsSource, {
  compilerOptions: {
    module: ts.ModuleKind.ESNext,
    target: ts.ScriptTarget.ES2022,
  },
});

const moduleUrl = `data:text/javascript;base64,${Buffer.from(outputText, "utf8").toString("base64")}`;
const {
  mergeWineDllOverrides,
  removeWineDllOverrides,
  normalizeDllStem,
} = await import(moduleUrl);

// normalizeDllStem
assert.equal(normalizeDllStem("dxgi.dll"), "dxgi");
assert.equal(normalizeDllStem("  WINMM.DLL "), "winmm");
assert.equal(normalizeDllStem("version"), "version");

// mergeWineDllOverrides edge cases & extraEnvVars (SteamDeck=0)
assert.equal(
  mergeWineDllOverrides("", "dxgi.dll"),
  'WINEDLLOVERRIDES="dxgi=n,b" %command%',
);

assert.equal(
  mergeWineDllOverrides("MANGOHUD=1 %command% -dx12", "dxgi.dll"),
  'MANGOHUD=1 WINEDLLOVERRIDES="dxgi=n,b" %command% -dx12',
);

assert.equal(
  mergeWineDllOverrides('WINEDLLOVERRIDES="dinput8=n,b" %command%', "dxgi.dll"),
  'WINEDLLOVERRIDES="dinput8=n,b;dxgi=n,b" %command%',
);

assert.equal(
  mergeWineDllOverrides("WINEDLLOVERRIDES=dxgi=n,b", "dxgi.dll"),
  'WINEDLLOVERRIDES="dxgi=n,b" %command%',
);

assert.equal(
  mergeWineDllOverrides("WINEDLLOVERRIDES=dinput8=n,b %command% --windowed", "winmm.dll"),
  'WINEDLLOVERRIDES="dinput8=n,b;winmm=n,b" %command% --windowed',
);

assert.equal(
  mergeWineDllOverrides('MANGOHUD=1 WINEDLLOVERRIDES="dxgi=n;dinput8=n,b" %command%', "dxgi.dll"),
  'MANGOHUD=1 WINEDLLOVERRIDES="dxgi=n,b;dinput8=n,b" %command%',
);

assert.equal(
  mergeWineDllOverrides('WINEDLLOVERRIDES="dxgi=n,b" %command%', "dxgi.dll"),
  'WINEDLLOVERRIDES="dxgi=n,b" %command%',
);

assert.equal(
  mergeWineDllOverrides("", "winmm.dll", ["SteamDeck=0"]),
  'WINEDLLOVERRIDES="winmm=n,b" SteamDeck=0 %command%',
);

assert.equal(
  mergeWineDllOverrides("SteamDeck=0 %command%", "winmm.dll"),
  'SteamDeck=0 WINEDLLOVERRIDES="winmm=n,b" %command%',
);

assert.equal(
  mergeWineDllOverrides('WINEDLLOVERRIDES="winmm=n,b SteamDeck=0" %command%', "winmm.dll"),
  'WINEDLLOVERRIDES="winmm=n,b" %command%',
);

// removeWineDllOverrides edge cases & stripping =b / mode handling
assert.equal(
  removeWineDllOverrides('WINEDLLOVERRIDES="dxgi=n,b" %command%', "dxgi.dll"),
  "",
);

assert.equal(
  removeWineDllOverrides("WINEDLLOVERRIDES=dxgi=n %command%", "dxgi.dll"),
  "",
);

assert.equal(
  removeWineDllOverrides('WINEDLLOVERRIDES="dinput8=n,b;dxgi=n,b" %command%', "dxgi.dll"),
  'WINEDLLOVERRIDES="dinput8=n,b" %command%',
);

assert.equal(
  removeWineDllOverrides('MANGOHUD=1 WINEDLLOVERRIDES="dxgi=n,b" %command% -dx12', "dxgi.dll"),
  "MANGOHUD=1 %command% -dx12",
);

assert.equal(
  removeWineDllOverrides('WINEDLLOVERRIDES="dinput8=n,b" %command%', "dxgi.dll"),
  'WINEDLLOVERRIDES="dinput8=n,b" %command%',
);

assert.equal(
  removeWineDllOverrides("MANGOHUD=1 %command% -dx12", "dxgi.dll"),
  "MANGOHUD=1 %command% -dx12",
);

console.log("test_launch_options.mjs: all assertions passed");
