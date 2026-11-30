import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const ts = require("typescript");

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const tsPath = path.resolve(__dirname, "../src/utils/dropdownGuard.ts");
const tsSource = fs.readFileSync(tsPath, "utf8");

const { outputText } = ts.transpileModule(tsSource, {
  compilerOptions: {
    module: ts.ModuleKind.ESNext,
    target: ts.ScriptTarget.ES2022,
  },
});

const moduleUrl = `data:text/javascript;base64,${Buffer.from(outputText, "utf8").toString("base64")}`;
const {
  createDropdownReopenGuard,
  DEFAULT_DROPDOWN_REOPEN_LOCKOUT_MS,
  GAMEPAD_BUTTON_OK,
} = await import(moduleUrl);

const DIR_UP = 9;
const DIR_DOWN = 10;
const CANCEL = 2;

// 1. Fresh guard allows opening and non-repeat OK/click input
const guard = createDropdownReopenGuard();
assert.equal(DEFAULT_DROPDOWN_REOPEN_LOCKOUT_MS, 400);
assert.equal(GAMEPAD_BUTTON_OK, 1);
assert.equal(guard.canOpenMenu(100), true);
assert.equal(guard.shouldBlockInputEvent({ type: "click" }, 100), false);
assert.equal(guard.shouldBlockInputEvent({ type: "vgp_onokbutton" }, 100), false);
assert.equal(
  guard.shouldBlockInputEvent({ type: "vgp_onbuttondown", detail: { button: GAMEPAD_BUTTON_OK } }, 100),
  false
);
assert.equal(
  guard.shouldBlockInputEvent({ type: "vgp_onbuttonup", detail: { button: GAMEPAD_BUTTON_OK } }, 100),
  false
);

// 2. Immediately after markClosed(1000), menu open and OK/click events are blocked until 1400ms
guard.markClosed(1000);
assert.equal(guard.getLockoutUntil(), 1400);
for (const t of [1000, 1200, 1399]) {
  assert.equal(guard.canOpenMenu(t), false);
  assert.equal(guard.shouldBlockInputEvent({ type: "click" }, t), true);
  assert.equal(guard.shouldBlockInputEvent({ type: "vgp_onokbutton" }, t), true);
  assert.equal(
    guard.shouldBlockInputEvent({ type: "vgp_onbuttondown", detail: { button: GAMEPAD_BUTTON_OK } }, t),
    true
  );
  assert.equal(
    guard.shouldBlockInputEvent({ type: "vgp_onbuttonup", detail: { button: GAMEPAD_BUTTON_OK } }, t),
    true
  );
}

// 3. During lockout (1200ms), non-OK gamepad buttons are NOT blocked
for (const btn of [DIR_UP, DIR_DOWN, CANCEL]) {
  assert.equal(
    guard.shouldBlockInputEvent({ type: "vgp_onbuttondown", detail: { button: btn } }, 1200),
    false
  );
  assert.equal(
    guard.shouldBlockInputEvent({ type: "vgp_onbuttonup", detail: { button: btn } }, 1200),
    false
  );
}

// 4. At and after 1400ms, menu open and non-repeat OK/click events are allowed again
for (const t of [1400, 1401, 5000]) {
  assert.equal(guard.canOpenMenu(t), true);
  assert.equal(guard.shouldBlockInputEvent({ type: "click" }, t), false);
  assert.equal(guard.shouldBlockInputEvent({ type: "vgp_onokbutton" }, t), false);
  assert.equal(
    guard.shouldBlockInputEvent({ type: "vgp_onbuttondown", detail: { button: GAMEPAD_BUTTON_OK } }, t),
    false
  );
  assert.equal(
    guard.shouldBlockInputEvent({ type: "vgp_onbuttonup", detail: { button: GAMEPAD_BUTTON_OK } }, t),
    false
  );
}

// 5. Repeat OK events are ALWAYS blocked (fresh or long after lockout), while repeat D-pad is allowed
const freshGuard = createDropdownReopenGuard();
assert.equal(
  freshGuard.shouldBlockInputEvent({ type: "vgp_onokbutton", detail: { is_repeat: true } }, 50),
  true
);
assert.equal(
  freshGuard.shouldBlockInputEvent(
    { type: "vgp_onbuttondown", detail: { button: GAMEPAD_BUTTON_OK, is_repeat: true } },
    50
  ),
  true
);
assert.equal(
  guard.shouldBlockInputEvent({ type: "vgp_onokbutton", detail: { is_repeat: true } }, 10000),
  true
);
assert.equal(
  guard.shouldBlockInputEvent(
    { type: "vgp_onbuttondown", detail: { button: GAMEPAD_BUTTON_OK, is_repeat: true } },
    10000
  ),
  true
);
assert.equal(
  guard.shouldBlockInputEvent(
    { type: "vgp_onbuttondown", detail: { button: DIR_UP, is_repeat: true } },
    10000
  ),
  false
);

// 6. Custom lockoutMs and reset()
const customGuard = createDropdownReopenGuard(250);
customGuard.markClosed(2000);
assert.equal(customGuard.canOpenMenu(2249), false);
assert.equal(customGuard.canOpenMenu(2250), true);

customGuard.markClosed(3000);
assert.equal(customGuard.canOpenMenu(3100), false);
customGuard.reset();
assert.equal(customGuard.getLockoutUntil(), 0);
assert.equal(customGuard.canOpenMenu(3100), true);

console.log("test_dropdown_guard.mjs: all assertions passed");
