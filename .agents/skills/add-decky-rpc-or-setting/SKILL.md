---
name: add-decky-rpc-or-setting
description: >-
  Checklist for adding a new HelixSR-Scaler INI/live setting or a new Decky
  backend RPC end-to-end across Python backend, ASI C++ bridge, TypeScript UI,
  and unit tests. Use when exposing a new setting or RPC method.
---

# Add a Decky RPC or Scaler Setting

## Adding a New Scaler Setting

1. **Classify & map in Python (`py_modules/helixsr_decky/`):**
   - Add the key to `constants.py` (`LIVE_SAFE_SCALER_KEYS` if live-changeable via ASI, or `RESTART_REQUIRED_SCALER_KEYS` if launch-time only, plus companion INI mapping if applicable).
   - Ensure `ini_manager.py` reads/writes the key cleanly through `IniDocument` without disturbing comments or formatting.
2. **Wire live IPC (only if live-safe):**
   - Add the field and parser in `asi/src/ini_cmd.hpp` (`BridgeCommand`) and `py_modules/helixsr_decky/live_bridge.py`.
   - Apply the field in `asi/src/scaler_bindings.hpp` (`apply_command`) and rebuild with `bash asi/build.sh --require-zig`.
3. **Expose in QAM UI (`src/components/ScalerSettingsSection.tsx`):**
   - Place live-safe controls under **Live Controls** and restart-required controls under **Engine & Spoofing**.
4. **Add tests:**
   - Cover INI round-tripping in `tests/test_ini_manager.py` and live command formatting in `tests/test_live_bridge.py`.

## Adding a New Decky RPC Method

1. Implement `async def <method_name>(self, ...)` on `Plugin` in `main.py` returning a `{ "ok": bool, ... }` dict (calling `self._ensure_initialized()` and offloading blocking I/O with `asyncio.to_thread`).
2. Add matching response types in `src/types.ts` and `callable<...>("...")` wrapper in `src/api.ts`.
3. Add an `IsolatedAsyncioTestCase` in `tests/` and run `npm run typecheck && npm run build && make test && make zip`.
