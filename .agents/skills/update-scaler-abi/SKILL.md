---
name: update-scaler-abi
description: >-
  Guides updating asi/src/scaler_bindings.hpp when upstream lonewolf0622/HelixSR
  bundles a new HelixSR-Scaler (OptiScaler.dll) binary, rebuilding
  bin/HelixSRDeckyBridge.asi, and verifying PE32+ headers. Use when upgrading
  HelixSR-Scaler ABI offsets or hook RVAs.
---

# Update HelixSR-Scaler ASI ABI Bindings

`HelixSRDeckyBridge.asi` hooks `OptiScaler.dll`'s `MenuCommon::RenderMenu` callsite on the game's render thread and writes directly into `Config` (`CustomOptional<T>`) and `State::Instance()`. Because `OptiScaler.dll` RVAs and struct offsets are version-specific, the bridge verifies PE identity before hooking and falls back to INI-only mode if any check fails.

## Steps

1. **Inspect the new `OptiScaler.dll` binary:**
   - Extract the PE `TimeDateStamp` (`FileHeader.TimeDateStamp`) and `SizeOfImage` (`OptionalHeader.SizeOfImage`).
   - Locate `MenuCommon::RenderMenu` RVA, its callsite RVA, and the 5-byte `E8 <rel32>` call instruction bytes.
   - Verify `kMenuInitedRva`, `kConfigPtrRva`, `kStateInstanceRva`, `kUpdateDlssgOptionsRva`, `State` offsets, and `Config` `CustomOptional<T>` offsets. See [abi-offsets.md](./references/abi-offsets.md) for the field inventory.
2. **Update [`asi/src/scaler_bindings.hpp`](../../../asi/src/scaler_bindings.hpp):**
   - Update `kExpectedTimeDateStamp`, `kExpectedSizeOfImage`, `kRenderMenuRva`, `kRenderMenuCallsiteRva`, `kExpectedCallsiteBytes`, and any changed RVAs/offsets.
3. **Rebuild `bin/HelixSRDeckyBridge.asi` with Zig:**
   ```bash
   bash asi/build.sh --require-zig
   ```
4. **Verify PE headers, tests, and package:**
   ```bash
   make test && make zip
   ```
   Confirm `scripts/verify_zip.py` reports a valid PE32+ x86-64 binary.
