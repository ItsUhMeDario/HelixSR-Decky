# GitHub Copilot Instructions for HelixSR-Decky

HelixSR-Decky is a SteamOS Decky Loader plugin (`main.py` + `py_modules/helixsr_decky/`, `src/` TypeScript/React QAM UI, and `asi/` Windows x64 `HelixSRDeckyBridge.asi`).

## Key Rules

- **Security & TLS:** Never use `ssl.CERT_NONE`; always use `ssl_utils.create_verified_ssl_context()` and pass `SSL_CERT_FILE` / `REQUESTS_CA_BUNDLE` to setup subprocesses. Verify `SHA256SUMS.txt` before extracting HelixSR releases.
- **Decky Paths:** Store settings/manifests in `DECKY_PLUGIN_SETTINGS_DIR` and caches/downloads in `DECKY_PLUGIN_RUNTIME_DIR`. Never write to `DECKY_PLUGIN_DIR` at runtime.
- **Fast Steam-Only Discovery:** Keep `list_steam_apps_fast()` metadata-only (no `os.walk`); use `inspect_game_cached()` for deep directory inspection. Only enumerate Steam libraries and Steam `shortcuts.vdf` entries.
- **QAM Selection & Unsigned 32-bit AppIDs:** Preserve selection state in `src/utils/gameSelection.ts` with `selectionEpoch` guards, keep `alwaysRender: true` with `useQuickAccessVisible()` polling guards, and never use JS bitwise operators on `app_id`.
- **INI & Native Bridge Safety:** Preserve comments/BOM/line-endings via `IniDocument` in `ini_manager.py`, and keep PE `TimeDateStamp` / `SizeOfImage` / callsite verification intact in `asi/src/scaler_bindings.hpp`.

## Verification

Always run after edits:

```bash
npm run typecheck && npm run build && make test && make zip
```
