# HelixSR-Decky Agent Guidelines

HelixSR-Decky is a Decky Loader plugin for SteamOS Game Mode that installs, updates, applies, and live-configures **HelixSR** and **HelixSR-Scaler** without leaving Game Mode.

## Repository Map

- `main.py` — Decky Python backend entrypoint (`Plugin` RPC methods including `install_reframework`, `remove_reframework`, and `decky.emit` progress events). Type-checked against `decky.pyi`.
- `py_modules/helixsr_decky/` — Core Python modules:
  - `constants.py` — Upstream URLs, INI key maps (`LIVE_SAFE_SCALER_KEYS`, `RESTART_REQUIRED_SCALER_KEYS`), presets (`deck_balanced`, `deck_quality`), Proton paths.
  - `ssl_utils.py` — Verified CA bundle discovery (`SSL_CERT_FILE`, `certifi`, SteamOS system CA bundles) and `create_verified_ssl_context()`.
  - `release_manager.py` — Stable `lonewolf0622/HelixSR` release check/download, `SHA256SUMS.txt` verification, zip-slip-safe extraction, and `settings.json` persistence (`build_options`, `selected_app_id`).
  - `setup_runner.py` — Proton discovery, background `helixsr-setup.sh` execution with `SSL_CERT_FILE` injection, per-game patching (`s` / `f` / `r`) via `setup/helixsr_bridge.py`, and `OptiScaler/plugins/HelixSRDeckyBridge.asi` deployment.
  - `reframework.py` — RE Engine `REFramework` verified installer (`install_reframework`), SHA-256 validation, PE32+ x64 `dinput8.dll` checks, and safe removal (`remove_reframework`).
  - `steam_apps.py` — Fast metadata-only Steam & Non-Steam shortcut scanner (`list_steam_apps_fast`), cached deep inspector (`inspect_game_cached`), RE Engine detection, and RDR2/DX11 compat profiles.
  - `ini_manager.py` — Comment-, BOM-, and CRLF-preserving `IniDocument` plus `OptiScaler.ini` + companion INI sync (`HelixSR/helixsr.ini`, `hlx_fsr4.ini`, `HelixSR-FG/dlssg/helixsr.ini`).
  - `live_bridge.py` — File-based IPC (`.helixsr_decky_cmd.ini` & `.helixsr_decky_state.json`) with `HelixSRDeckyBridge.asi` and `wait_for_live_ack`.
- `src/` — TypeScript + React Decky QAM frontend (`@decky/api`, `@decky/ui`):
  - `src/index.tsx` — `definePlugin` (`alwaysRender: true`) + tab host (`Game` / `HelixSR Core`).
  - `src/api.ts` & `src/types.ts` — Typed RPC wrappers and backend event listeners.
  - `src/utils/gameSelection.ts` — Module-level game selection store, `selectionEpoch` race guard, and `preferred_proxy_dll`.
  - `src/utils/launchOptions.ts` — `WINEDLLOVERRIDES` launch option merger/remover, `extraEnvVars`, and clipboard helper.
  - `src/components/` — `GamePatcherSection.tsx`, `ScalerSettingsSection.tsx` (buffered `Apply Changes` UI), `CoreSetupView.tsx`.
- `asi/` — Windows x64 ASI plugin (`asi/src/{bridge.cpp,scaler_bindings.hpp,ini_cmd.hpp}`), compiled with Zig (`asi/build.sh`) to `bin/HelixSRDeckyBridge.asi`, targeting dual `RenderMenu` callsites (`0x44726d` + `0x448971`).
- `scripts/verify_zip.py` — Decky plugin zip and PE32+ x86-64 ASI verifier.
- `tests/` — Python `unittest` suite (`tests/test_*.py`) and Node TS-transpiled tests (`tests/*.mjs`).

## Non-Negotiable Engineering Guardrails

1. **TLS & Release Integrity:** Always use `ssl_utils.create_verified_ssl_context()` and pass `SSL_CERT_FILE` / `REQUESTS_CA_BUNDLE` to setup subprocesses. `ssl.CERT_NONE` is strictly forbidden. Always verify `SHA256SUMS.txt` and zip member paths before extracting.
2. **Decky Filesystem Boundaries:** Persist settings/manifests only under `DECKY_PLUGIN_SETTINGS_DIR` (`settings.json`, `patched_games.json`) and runtime downloads/caches under `DECKY_PLUGIN_RUNTIME_DIR`. Never write to `DECKY_PLUGIN_DIR` at runtime.
3. **Fast Steam-Only Discovery:** `list_steam_apps_fast()` must remain metadata-only (`libraryfolders.vdf`, `appmanifest_*.acf`, `shortcuts.vdf`) with **zero `os.walk`**. Deep directory scanning belongs exclusively in `inspect_game_cached()`. Scope is strictly Steam library games and Steam-registered Non-Steam shortcuts.
4. **QAM Lifecycle & Unsigned 32-bit AppIDs:** Keep `alwaysRender: true` in `src/index.tsx` paired with `useQuickAccessVisible()` polling guards in `ScalerSettingsSection.tsx`. Keep dropdown selection state in `src/utils/gameSelection.ts` with `selectionEpoch` guards. Never apply JS bitwise operators (`| 0`, `>>`, `&`) to `app_id` (Non-Steam shortcut IDs are `>= 0x80000000`).
5. **Round-Trip INI & Safe Native Hooking:** Preserve BOM, CRLF/LF, comments, and key casing via `IniDocument`. `HelixSRDeckyBridge.asi` must verify `OptiScaler.dll` `TimeDateStamp`, `SizeOfImage`, and dual `RenderMenu` callsites (`0x44726d` + `0x448971`) before hooking, falling back to INI-only mode on mismatch.

## Backend RPC & Event Contract (`src/api.ts` <-> `main.py`)

- **Core:** `get_core_status`, `check_for_updates(force)`, `install_and_build_helixsr(build_preset_k, no_fg, vulkan, rebuild)`, `cancel_build`, `set_build_options(options)`
- **Games:** `list_steam_games(force_refresh)`, `set_selected_game(app_id)`, `inspect_game(app_id, exe_dir_override, force_refresh)`, `apply_game_method(app_id, exe_dir, way, proxy_dll, fg_on)`, `update_all_games`
- **REFramework:** `install_reframework(exe_dir, app_id)`, `remove_reframework(exe_dir, app_id)`
- **Live Settings:** `get_game_settings(exe_dir, way)`, `update_game_settings(exe_dir, updates, way)`, `apply_preset(exe_dir, preset_id)`, `toggle_in_game_overlay(exe_dir)`, `wait_for_live_ack`
- **Events (`decky.emit`):** `download_progress`, `build_progress`

## Required Verification Command

Before finishing any code change, run:

```bash
npm run typecheck && npm run build && make test && make zip
```

## Workspace Skills

Task-specific runbooks live in `.agents/skills/`:
- `build-verify-package` — Build ASI, bundle frontend, run all tests, and verify `HelixSR-Decky.zip`.
- `update-scaler-abi` — Update `asi/src/scaler_bindings.hpp` for a new bundled `HelixSR-Scaler` (`OptiScaler.dll`).
- `add-decky-rpc-or-setting` — Add a new INI/live scaler setting or Decky RPC end-to-end.
