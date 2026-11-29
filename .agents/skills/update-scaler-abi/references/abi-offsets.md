# HelixSR-Scaler v2.3.1 ABI Offset Reference

Current targets in `asi/src/scaler_bindings.hpp` are verified against `OptiScaler.dll` bundled in `HelixSR v3.4.1` (`HelixSR Scaler v2.3.1`):

- **PE Identity:**
  - `kExpectedTimeDateStamp = 0x6afbd4d8u`
  - `kExpectedSizeOfImage = 0x1c6c000u`
- **Hook & Globals:**
  - `kRenderMenuRva = 0x432940u`, `kRenderMenuCallsiteDxRva = 0x44726du`, `kRenderMenuCallsiteOverlayRva = 0x448971u`, `kExpectedCallsiteBytes[5]`
  - `kMenuInitedRva = 0x1c03cf1u`, `kConfigPtrRva = 0x1c01d40u`, `kStateInstanceRva = 0x1bef3a0u`, `kHelixSrDlssCacheRva = 0x1bd0c18u`
  - `kUpdateDlssgOptionsRva = 0x285200u`, `kOptStringAssignRva = 0x3b73d0u`, `kOperatorDeleteSizedRva = 0x5c3bd4u`
- **State (`State::Instance()`):**
  - `kStateCurrentApi = 0x640u`, `kStateSwapchainApi = 0x644u`, `kStateFgChanged = 0x43au`, `kStateScChanged = 0x43bu`, `kStateChangeBackendFirst = 0x668u`, `kStateChangeBackendLast = 0x670u`, `kStateNewBackend = 0x6a8u`, `kStateCurrentFeature = 0xad0u`
- **Config (`CustomOptional<T>`):**
  - `bool` fields (6 bytes): `kCfgHelixSRDlss = 0x148u`, `kCfgOverrideSharpness = 0xac8u`, `kCfgPauseFGInMenu = 0x12e0u`, `kCfgFGEnabled = 0x1dceu`, `kCfgFGDLSSGOverrideForceDMFG = 0x2074u`, `kCfgFGDLSSGForceDMFG = 0x207au`
  - `int32_t` / `float` fields (24 bytes): `kCfgSharpness = 0xad0u`, `kCfgDx11Upscaler = 0x1704u`, `kCfgDx12Upscaler = 0x171cu`, `kCfgVulkanUpscaler = 0x1734u`, `kCfgFfxUpscalerIndex = 0x178cu`, `kCfgFfxVkUpscalerIndex = 0x1898u`, `kCfgFfxFGIndex = 0x18b0u`, `kCfgFGDLSSGOverrideInterpCount = 0x205cu`, `kCfgFGDLSSGFramerateTargetDMFG = 0x2080u`
  - `std::string` fields (`0x78` bytes): `kCfgDlssModel = 0x11f0u`, `kCfgDx12CustomUpscaler = 0x17a8u`, `kCfgVulkanCustomUpscaler = 0x1820u`
