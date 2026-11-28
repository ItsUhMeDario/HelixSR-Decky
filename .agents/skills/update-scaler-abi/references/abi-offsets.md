# HelixSR-Scaler v2.3.1 ABI Offset Reference

Current targets in `asi/src/scaler_bindings.hpp` are verified against `OptiScaler.dll` bundled in `HelixSR v3.4.1` (`HelixSR Scaler v2.3.1`):

- **PE Identity:**
  - `kExpectedTimeDateStamp = 0x6afbd4d8u`
  - `kExpectedSizeOfImage = 0x1c6c000u`
- **Hook & Globals:**
  - `kRenderMenuRva`, `kRenderMenuCallsiteRva`, `kExpectedCallsiteBytes[5]`
  - `kMenuInitedRva`, `kConfigPtrRva`, `kStateInstanceRva`, `kUpdateDlssgOptionsRva`
- **State (`State::Instance()`):**
  - `kStateCurrentApi`, `kStateFgChanged`, `kStateScChanged`, `kStateChangeBackendFirst`, `kStateChangeBackendLast`, `kStateNewBackend`
- **Config (`CustomOptional<T>`):**
  - `bool` fields (6 bytes): `kCfgOverrideSharpness`, `kCfgPauseFGInMenu`, `kCfgFGEnabled`, `kCfgFGDLSSGOverrideForceDMFG`, `kCfgFGDLSSGForceDMFG`
  - `int32_t` / `float` fields (24 bytes): `kCfgSharpness`, `kCfgDx11Upscaler`, `kCfgDx12Upscaler`, `kCfgVulkanUpscaler`, `kCfgFfxUpscalerIndex`, `kCfgFfxFGIndex`, `kCfgFGDLSSGOverrideInterpCount`, `kCfgFGDLSSGFramerateTargetDMFG`
