# Contributing to HelixSR-Decky

Thank you for helping improve **HelixSR-Decky**!

## Development Setup

### Requirements

- **Python 3.11+**
- **Node.js 18+** and `npm`
- **Zig 0.13.0+** (`zig` in `PATH`, `ZIG=/path/to/zig`, or `/tmp/zig/zig`) when modifying `asi/src/*`

```bash
npm ci
```

## Build, Test & Packaging

```bash
# Typecheck + Rollup QAM bundle
npm run typecheck && npm run build

# Cross-compile Windows x64 ASI bridge (uses prebuilt bin/ if Zig is absent and asi/src/* is unchanged)
bash asi/build.sh

# Run Python unittest suite and Node regression tests
make test

# Build and verify HelixSR-Decky.zip
make zip
```

## Decky Loader & Engineering Guidelines

1. **Filesystem Boundaries:** Persist user settings and manifests under `DECKY_PLUGIN_SETTINGS_DIR` and runtime caches/downloads under `DECKY_PLUGIN_RUNTIME_DIR`. Never write into `DECKY_PLUGIN_DIR` at runtime.
2. **TLS & Release Integrity:** Always use `ssl_utils.create_verified_ssl_context()` and pass `SSL_CERT_FILE` / `REQUESTS_CA_BUNDLE` to setup subprocesses. Never disable certificate verification (`CERT_NONE`), and never skip `SHA256SUMS.txt` checks.
3. **Steam-Only Discovery & Fast Scanning:** Keep `list_steam_apps_fast()` metadata-only (zero `os.walk`). Scope discovery strictly to Steam libraries and Steam-registered `shortcuts.vdf` entries.
4. **QAM Lifecycle & Non-Steam AppIDs:** Keep `alwaysRender: true` paired with `useQuickAccessVisible()` polling guards. Non-Steam shortcut IDs are unsigned 32-bit integers (`>= 0x80000000`) — never apply JS bitwise operators (`| 0`, `>>`, `&`) to `app_id`.
5. **ASI ABI Safety:** Always verify `OptiScaler.dll` `TimeDateStamp`, `SizeOfImage`, and the 5-byte `RenderMenu` callsite in `asi/src/scaler_bindings.hpp` before hooking.

## AI Coding Agents

If you use an AI coding assistant, see [AGENTS.md](AGENTS.md) and the runbooks in [.agents/skills/](.agents/skills/).
