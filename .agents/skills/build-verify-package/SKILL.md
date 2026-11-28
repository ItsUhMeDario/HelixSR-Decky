---
name: build-verify-package
description: >-
  Builds the Windows x64 ASI bridge, typechecks and bundles the React QAM frontend,
  runs Python unittest and Node regression tests, and packages and verifies
  HelixSR-Decky.zip. Use when asked to build, test, verify, or package a release.
---

# Build, Verify, and Package HelixSR-Decky

## Steps

1. **Build the ASI bridge (optional if `zig` is absent and `asi/src/*` is unchanged):**
   ```bash
   bash asi/build.sh
   ```
   Pass `--require-zig` in CI or after editing `asi/src/*` so stale binaries fail fast.
2. **Typecheck and bundle the QAM frontend:**
   ```bash
   npm run typecheck && npm run build
   ```
   Confirm `dist/index.js` is emitted with zero TypeScript errors.
3. **Run all automated tests:**
   ```bash
   make test
   ```
   This runs `python3 -m unittest discover -s tests -v`, `node tests/test_launch_options.mjs`, and `node tests/test_game_selection.mjs`.
4. **Package and validate the Decky release zip:**
   ```bash
   make zip
   ```
   This stages `HelixSR/`, strips `__pycache__`, creates `HelixSR-Decky.zip`, and runs `python3 scripts/verify_zip.py HelixSR-Decky.zip` (validating required files, full GPL-3.0 `LICENSE`, JSON syntax, PE32+ x86-64 headers on `HelixSRDeckyBridge.asi`, and absence of forbidden dev/cache directories).
