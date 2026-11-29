#pragma once

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

#include <cstdint>
#include <cstring>

#include "ini_cmd.hpp"

namespace helixsr::scaler {

// Verified HelixSR Scaler v2.3.1 (OptiScaler.dll) PE identifiers and RVAs.
inline constexpr uint32_t kExpectedTimeDateStamp = 0x6afbd4d8u;
inline constexpr uint32_t kExpectedSizeOfImage = 0x1c6c000u;

inline constexpr uintptr_t kRenderMenuRva = 0x432940u;
inline constexpr uintptr_t kRenderMenuCallsiteDxRva = 0x44726du;
inline constexpr uint8_t kExpectedCallsiteDxBytes[5] = {0xE8, 0xCE, 0xB6, 0xFE, 0xFF};
inline constexpr uintptr_t kRenderMenuCallsiteOverlayRva = 0x448971u;
inline constexpr uint8_t kExpectedCallsiteOverlayBytes[5] = {0xE9, 0xCA, 0x9F, 0xFE, 0xFF};

inline constexpr uintptr_t kMenuInitedRva = 0x1c03cf1u;
inline constexpr uintptr_t kConfigPtrRva = 0x1c01d40u;
inline constexpr uintptr_t kStateInstanceRva = 0x1bef3a0u;
inline constexpr uintptr_t kHelixSrDlssCacheRva = 0x1bd0c18u;
inline constexpr uintptr_t kUpdateDlssgOptionsRva = 0x285200u;
inline constexpr uintptr_t kOptStringAssignRva = 0x3b73d0u;
inline constexpr uintptr_t kOperatorDeleteSizedRva = 0x5c3bd4u;

// State offsets relative to State::Instance().
inline constexpr uintptr_t kStateCurrentApi = 0x640u;
inline constexpr uintptr_t kStateSwapchainApi = 0x644u;
inline constexpr uintptr_t kStateFgChanged = 0x43au;
inline constexpr uintptr_t kStateScChanged = 0x43bu;
inline constexpr uintptr_t kStateChangeBackendFirst = 0x668u;
inline constexpr uintptr_t kStateChangeBackendLast = 0x670u;
inline constexpr uintptr_t kStateNewBackend = 0x6a8u;
inline constexpr uintptr_t kStateCurrentFeature = 0xad0u;

// Config CustomOptional<T> offsets (verified against OptiScaler.dll v2.3.1).
inline constexpr uintptr_t kCfgHelixSRDlss = 0x148u;                     // bool (6B)
inline constexpr uintptr_t kCfgOverrideSharpness = 0xac8u;               // bool (6B)
inline constexpr uintptr_t kCfgSharpness = 0xad0u;                       // float (24B)
inline constexpr uintptr_t kCfgDlssModel = 0x11f0u;                      // std::string (0x78B)
inline constexpr uintptr_t kCfgPauseFGInMenu = 0x12e0u;                  // bool (6B)
inline constexpr uintptr_t kCfgDx11Upscaler = 0x1704u;                   // int32_t (24B)
inline constexpr uintptr_t kCfgDx12Upscaler = 0x171cu;                   // int32_t (24B)
inline constexpr uintptr_t kCfgVulkanUpscaler = 0x1734u;                 // int32_t (24B)
inline constexpr uintptr_t kCfgFfxUpscalerIndex = 0x178cu;               // int32_t (24B)
inline constexpr uintptr_t kCfgDx12CustomUpscaler = 0x17a8u;             // std::string (0x78B)
inline constexpr uintptr_t kCfgVulkanCustomUpscaler = 0x1820u;           // std::string (0x78B)
inline constexpr uintptr_t kCfgFfxVkUpscalerIndex = 0x1898u;             // int32_t (24B)
inline constexpr uintptr_t kCfgFfxFGIndex = 0x18b0u;                     // int32_t (24B)
inline constexpr uintptr_t kCfgFGEnabled = 0x1dceu;                      // bool (6B)
inline constexpr uintptr_t kCfgFGDLSSGOverrideInterpCount = 0x205cu;     // int32_t (24B)
inline constexpr uintptr_t kCfgFGDLSSGOverrideForceDMFG = 0x2074u;       // bool (6B)
inline constexpr uintptr_t kCfgFGDLSSGForceDMFG = 0x207au;               // bool (6B)
inline constexpr uintptr_t kCfgFGDLSSGFramerateTargetDMFG = 0x2080u;     // float (24B)

struct ChangeBackendEntry {
    uint32_t handle;
    uint8_t changed;
    uint8_t pad[3];
};
static_assert(sizeof(ChangeBackendEntry) == 8, "ChangeBackendEntry must be 8 bytes");

struct MsvcStdString {
    union {
        char buf[16];
        const char* ptr;
    };
    uint64_t size;
    uint64_t cap;
};
static_assert(sizeof(MsvcStdString) == 32, "MsvcStdString must be 32 bytes");

struct StateSnapshot {
    bool menu_inited = false;
    bool upscaler_active = false;
    uint32_t api = 0;
    int32_t active_backend = -1;
    int32_t ffx_index = 0;
    char custom_upscaler[64] = {};
    char dlss_model[16] = {};
};

inline bool verify_core_pe(HMODULE core_module, uintptr_t& out_base) noexcept {
    out_base = 0;
    if (!core_module) {
        return false;
    }

    const auto base = reinterpret_cast<uintptr_t>(core_module);
    const auto* dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(base);
    if (dos->e_magic != IMAGE_DOS_SIGNATURE || dos->e_lfanew <= 0 || dos->e_lfanew >= 0x1000) {
        return false;
    }

    const auto* nt = reinterpret_cast<const IMAGE_NT_HEADERS64*>(base + static_cast<uintptr_t>(dos->e_lfanew));
    if (nt->Signature != IMAGE_NT_SIGNATURE ||
        nt->OptionalHeader.Magic != IMAGE_NT_OPTIONAL_HDR64_MAGIC) {
        return false;
    }

    if (nt->FileHeader.TimeDateStamp != kExpectedTimeDateStamp ||
        nt->OptionalHeader.SizeOfImage != kExpectedSizeOfImage) {
        return false;
    }

    out_base = base;
    return true;
}

inline bool verify_render_menu_callsite(uintptr_t core_base) noexcept {
    const auto* dx_bytes = reinterpret_cast<const uint8_t*>(core_base + kRenderMenuCallsiteDxRva);
    const auto* ov_bytes = reinterpret_cast<const uint8_t*>(core_base + kRenderMenuCallsiteOverlayRva);
    return std::memcmp(dx_bytes, kExpectedCallsiteDxBytes, sizeof(kExpectedCallsiteDxBytes)) == 0 &&
           std::memcmp(ov_bytes, kExpectedCallsiteOverlayBytes, sizeof(kExpectedCallsiteOverlayBytes)) == 0;
}

inline bool is_menu_inited(uintptr_t core_base) noexcept {
    if (!core_base) {
        return false;
    }
    return *reinterpret_cast<const volatile uint8_t*>(core_base + kMenuInitedRva) == 1;
}

inline void write_opt_bool(uint8_t* p, bool v) noexcept {
    p[0] = v ? 1 : 0;
    p[1] = 1;
    p[5] = 0;
}

template <typename T>
inline void write_opt_val(uint8_t* p, T v) noexcept {
    std::memcpy(p, &v, sizeof(T));
    p[4] = 1;
    p[20] = 0;
}

inline void reset_opt_val(uint8_t* p) noexcept {
    p[4] = 0;
    p[20] = 0;
}

inline int32_t read_opt_i32(const uint8_t* p) noexcept {
    if (!p) {
        return -1;
    }
    int32_t val = -1;
    if (p[4] != 0) {
        std::memcpy(&val, p, sizeof(val));
        return val;
    }
    std::memcpy(&val, p + 8, sizeof(val));
    return val;
}

inline void write_opt_string(uintptr_t core_base, uint8_t* opt, const char* str) noexcept {
    if (!core_base || !opt || !str) {
        return;
    }
    MsvcStdString s{};
    const size_t len = std::strlen(str);
    if (len <= 15u) {
        if (len > 0u) {
            std::memcpy(s.buf, str, len);
        }
        s.buf[len] = '\0';
        s.size = len;
        s.cap = 15u;
    } else {
        s.ptr = str;
        s.size = len;
        s.cap = len | 0xFu;
    }
    opt[0x70] = 0;
    auto assign_fn = reinterpret_cast<void (*)(void*, const MsvcStdString*)>(
        core_base + kOptStringAssignRva);
    assign_fn(opt, &s);
}

inline void reset_opt_string(uintptr_t core_base, uint8_t* opt) noexcept {
    if (!core_base || !opt) {
        return;
    }
    opt[0x70] = 0;
    if (opt[0x20] != 1) {
        return;
    }
    uint64_t cap = 0;
    std::memcpy(&cap, opt + 0x18, sizeof(cap));
    if (cap >= 0x10u) {
        uint8_t* ptr = nullptr;
        std::memcpy(&ptr, opt, sizeof(ptr));
        if (ptr) {
            uint64_t dealloc_size = cap + 1u;
            void* raw_ptr = ptr;
            if (dealloc_size >= 0x1000u) {
                std::memcpy(&raw_ptr, ptr - 8, sizeof(raw_ptr));
                dealloc_size = cap + 0x28u;
            }
            auto op_delete = reinterpret_cast<void (*)(void*, uint64_t)>(
                core_base + kOperatorDeleteSizedRva);
            op_delete(raw_ptr, dealloc_size);
        }
    }
    std::memset(opt, 0, 0x20);
    opt[0x20] = 0;
}

inline void read_opt_string_cstr(const uint8_t* opt, char* out, size_t out_cap) noexcept {
    if (!out || out_cap == 0) {
        return;
    }
    out[0] = '\0';
    if (!opt || opt[0x20] != 1) {
        return;
    }
    uint64_t size = 0;
    uint64_t cap = 0;
    std::memcpy(&size, opt + 0x10, sizeof(size));
    std::memcpy(&cap, opt + 0x18, sizeof(cap));
    if (size == 0) {
        return;
    }
    const char* src = nullptr;
    if (cap >= 0x10u) {
        std::memcpy(&src, opt, sizeof(src));
    } else {
        src = reinterpret_cast<const char*>(opt);
    }
    if (!src) {
        return;
    }
    const size_t copy_len = (size < out_cap - 1u) ? static_cast<size_t>(size) : (out_cap - 1u);
    std::memcpy(out, src, copy_len);
    out[copy_len] = '\0';
}

inline int32_t current_api_upscaler(const uint8_t* cfg, uint32_t api) noexcept {
    if (!cfg) {
        return -1;
    }
    switch (api) {
        case 1:
            return read_opt_i32(cfg + kCfgDx11Upscaler);
        case 2:
            return read_opt_i32(cfg + kCfgDx12Upscaler);
        case 3:
            return read_opt_i32(cfg + kCfgVulkanUpscaler);
        default:
            return -1;
    }
}

inline uint32_t read_active_api(const uint8_t* state) noexcept {
    if (!state) {
        return 0;
    }
    uint32_t api = 0;
    std::memcpy(&api, state + kStateCurrentApi, sizeof(api));
    if (api >= 1u && api <= 3u) {
        return api;
    }
    uint32_t sc_api = 0;
    std::memcpy(&sc_api, state + kStateSwapchainApi, sizeof(sc_api));
    return (sc_api >= 1u && sc_api <= 3u) ? sc_api : api;
}

inline const char* api_to_string(uint32_t api) noexcept {
    switch (api) {
        case 1:
            return "dx11";
        case 2:
            return "dx12";
        case 3:
            return "vulkan";
        default:
            return "unknown";
    }
}

inline const char* backend_to_string(int32_t backend) noexcept {
    static constexpr const char* kNames[] = {
        "xess", "xess_12", "fsr21", "fsr21_12",
        "fsr22", "fsr22_12", "fsr23", "ffx",
        "ffx_12", "dlss", "dlss_12", "dlssd",
    };
    if (backend >= 0 && backend < static_cast<int32_t>(sizeof(kNames) / sizeof(kNames[0]))) {
        return kNames[backend];
    }
    return "unknown";
}

inline void mark_change_backend(uint8_t* state) noexcept {
    ChangeBackendEntry* first = nullptr;
    ChangeBackendEntry* last = nullptr;
    std::memcpy(&first, state + kStateChangeBackendFirst, sizeof(first));
    std::memcpy(&last, state + kStateChangeBackendLast, sizeof(last));

    if (!first || !last || last < first) {
        return;
    }

    const uintptr_t byte_span = reinterpret_cast<uintptr_t>(last) - reinterpret_cast<uintptr_t>(first);
    if ((byte_span % sizeof(ChangeBackendEntry)) != 0 ||
        byte_span > 4096u * sizeof(ChangeBackendEntry)) {
        return;
    }

    for (ChangeBackendEntry* it = first; it < last; ++it) {
        it->changed = 1;
    }
}

inline void send_toggle_overlay_key() noexcept {
    keybd_event(VK_INSERT, 0x52, KEYEVENTF_EXTENDEDKEY, 0);
    keybd_event(VK_INSERT, 0x52, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0);
}

inline void apply_command(uintptr_t core_base, const cmd::BridgeCommand& c) noexcept {
    if (c.action == cmd::CommandAction::ToggleOverlay) {
        send_toggle_overlay_key();
        return;
    }
    if (c.action != cmd::CommandAction::Apply || !core_base) {
        return;
    }

    uint8_t* cfg = *reinterpret_cast<uint8_t* const*>(core_base + kConfigPtrRva);
    if (!cfg) {
        return;
    }

    uint8_t* state = reinterpret_cast<uint8_t*>(core_base + kStateInstanceRva);
    const uint32_t current_api = read_active_api(state);

    if (c.has_override_sharpness) {
        write_opt_bool(cfg + kCfgOverrideSharpness, c.override_sharpness);
    }
    if (c.has_sharpness) {
        write_opt_val<float>(cfg + kCfgSharpness, c.sharpness);
    }
    if (c.has_pause_fg_in_menu) {
        write_opt_bool(cfg + kCfgPauseFGInMenu, c.pause_fg_in_menu);
    }

    if (c.has_helixsr_dlss) {
        write_opt_bool(cfg + kCfgHelixSRDlss, c.helixsr_dlss);
        *reinterpret_cast<volatile int32_t*>(core_base + kHelixSrDlssCacheRva) = -1;
    }
    if (c.has_dlss_model) {
        if (cmd::detail::iequals(c.dlss_model, "auto")) {
            reset_opt_string(core_base, cfg + kCfgDlssModel);
        } else {
            write_opt_string(core_base, cfg + kCfgDlssModel, c.dlss_model);
        }
    }

    if (c.has_dx11_upscaler) {
        if (c.dx11_upscaler == 12) {
            reset_opt_val(cfg + kCfgDx11Upscaler);
        } else {
            write_opt_val<int32_t>(cfg + kCfgDx11Upscaler, c.dx11_upscaler);
        }
    }
    if (c.has_dx12_upscaler) {
        if (c.has_dx12_custom) {
            write_opt_val<int32_t>(cfg + kCfgDx12Upscaler, 7);
            write_opt_string(core_base, cfg + kCfgDx12CustomUpscaler, c.dx12_custom);
        } else {
            reset_opt_string(core_base, cfg + kCfgDx12CustomUpscaler);
            if (c.dx12_upscaler == 12) {
                reset_opt_val(cfg + kCfgDx12Upscaler);
            } else {
                write_opt_val<int32_t>(cfg + kCfgDx12Upscaler, c.dx12_upscaler);
            }
        }
    }
    if (c.has_vulkan_upscaler) {
        if (c.has_vulkan_custom) {
            write_opt_val<int32_t>(cfg + kCfgVulkanUpscaler, 7);
            write_opt_string(core_base, cfg + kCfgVulkanCustomUpscaler, c.vulkan_custom);
        } else {
            reset_opt_string(core_base, cfg + kCfgVulkanCustomUpscaler);
            if (c.vulkan_upscaler == 12) {
                reset_opt_val(cfg + kCfgVulkanUpscaler);
            } else {
                write_opt_val<int32_t>(cfg + kCfgVulkanUpscaler, c.vulkan_upscaler);
            }
        }
    }

    bool trigger_backend_change = false;
    int32_t target_backend = -1;
    if (current_api == 1 && c.has_dx11_upscaler) {
        trigger_backend_change = true;
        target_backend = c.dx11_upscaler;
    } else if (current_api == 2 && c.has_dx12_upscaler) {
        trigger_backend_change = true;
        target_backend = c.has_dx12_custom ? 7 : c.dx12_upscaler;
    } else if (current_api == 3 && c.has_vulkan_upscaler) {
        trigger_backend_change = true;
        target_backend = c.has_vulkan_custom ? 7 : c.vulkan_upscaler;
    }

    if ((target_backend == 9 || target_backend == 10) &&
        !(c.has_helixsr_dlss && !c.helixsr_dlss)) {
        write_opt_bool(cfg + kCfgHelixSRDlss, true);
        *reinterpret_cast<volatile int32_t*>(core_base + kHelixSrDlssCacheRva) = -1;
    }

    if (c.has_ffx_upscaler_index) {
        write_opt_val<int32_t>(cfg + kCfgFfxUpscalerIndex, c.ffx_upscaler_index);
        write_opt_val<int32_t>(cfg + kCfgFfxVkUpscalerIndex, c.ffx_upscaler_index);
        if (!trigger_backend_change) {
            const int32_t upscaler = current_api_upscaler(cfg, current_api);
            if (upscaler >= 0 && upscaler <= 11) {
                trigger_backend_change = true;
                target_backend = upscaler;
            }
        }
    }

    if (c.has_dlss_model && !trigger_backend_change) {
        const int32_t upscaler = current_api_upscaler(cfg, current_api);
        if (upscaler >= 0 && upscaler <= 11) {
            trigger_backend_change = true;
            target_backend = upscaler;
        }
    }

    if (trigger_backend_change && target_backend >= 0) {
        std::memcpy(state + kStateNewBackend, &target_backend, sizeof(target_backend));
        mark_change_backend(state);
    }

    if (c.has_ffx_fg_index) {
        write_opt_val<int32_t>(cfg + kCfgFfxFGIndex, c.ffx_fg_index);
        state[kStateFgChanged] = 1;
        state[kStateScChanged] = 1;
    }

    if (c.has_fg_enabled) {
        write_opt_bool(cfg + kCfgFGEnabled, c.fg_enabled);
        state[kStateFgChanged] = 1;
    }

    bool dlssg_updated = false;
    if (c.has_fg_dlssg_override_interp_count) {
        write_opt_val<int32_t>(cfg + kCfgFGDLSSGOverrideInterpCount,
                               c.fg_dlssg_override_interp_count);
        dlssg_updated = true;
    }
    if (c.has_fg_dlssg_override_force_dmfg) {
        write_opt_bool(cfg + kCfgFGDLSSGOverrideForceDMFG, c.fg_dlssg_override_force_dmfg);
        dlssg_updated = true;
    }
    if (c.has_fg_dlssg_force_dmfg) {
        write_opt_bool(cfg + kCfgFGDLSSGForceDMFG, c.fg_dlssg_force_dmfg);
        dlssg_updated = true;
    }
    if (c.has_fg_dlssg_framerate_target_dmfg) {
        write_opt_val<float>(cfg + kCfgFGDLSSGFramerateTargetDMFG,
                             c.fg_dlssg_framerate_target_dmfg);
        dlssg_updated = true;
    }

    if (dlssg_updated) {
        auto update_dlssg =
            reinterpret_cast<void (*)()>(core_base + kUpdateDlssgOptionsRva);
        update_dlssg();
    }
}

inline StateSnapshot capture_snapshot(uintptr_t core_base) noexcept {
    StateSnapshot snap{};
    if (!core_base) {
        return snap;
    }
    snap.menu_inited = is_menu_inited(core_base);

    const uint8_t* state = reinterpret_cast<const uint8_t*>(core_base + kStateInstanceRva);
    snap.api = read_active_api(state);

    const void* cur_feat = nullptr;
    std::memcpy(&cur_feat, state + kStateCurrentFeature, sizeof(cur_feat));
    snap.upscaler_active = (cur_feat != nullptr);

    const uint8_t* cfg = *reinterpret_cast<const uint8_t* const*>(core_base + kConfigPtrRva);
    if (cfg) {
        snap.active_backend = current_api_upscaler(cfg, snap.api);
        const int32_t idx = read_opt_i32(cfg + kCfgFfxUpscalerIndex);
        snap.ffx_index = (idx >= 0) ? idx : 0;
        if (snap.api == 2) {
            read_opt_string_cstr(cfg + kCfgDx12CustomUpscaler,
                                 snap.custom_upscaler,
                                 sizeof(snap.custom_upscaler));
        } else if (snap.api == 3) {
            read_opt_string_cstr(cfg + kCfgVulkanCustomUpscaler,
                                 snap.custom_upscaler,
                                 sizeof(snap.custom_upscaler));
        }
        read_opt_string_cstr(cfg + kCfgDlssModel, snap.dlss_model, sizeof(snap.dlss_model));
    }
    if (snap.active_backend < 0 || snap.active_backend > 11) {
        int32_t nb = -1;
        std::memcpy(&nb, state + kStateNewBackend, sizeof(nb));
        if (nb >= 0 && nb <= 11) {
            snap.active_backend = nb;
        }
    }
    return snap;
}

}  // namespace helixsr::scaler
