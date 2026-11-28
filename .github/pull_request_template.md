## Summary

Describe what this PR changes and why.

## Verification Checklist

- [ ] `npm run typecheck && npm run build` passes
- [ ] `make test` passes (Python `unittest` + Node `.mjs` tests)
- [ ] `make zip` builds and passes `scripts/verify_zip.py`
- [ ] Changes respect Decky Loader filesystem boundaries (`DECKY_PLUGIN_SETTINGS_DIR` / `DECKY_PLUGIN_RUNTIME_DIR`) and verified TLS (`ssl_utils.create_verified_ssl_context`)
- [ ] If `asi/src/` changed, `bin/HelixSRDeckyBridge.asi` was rebuilt with `bash asi/build.sh --require-zig`
