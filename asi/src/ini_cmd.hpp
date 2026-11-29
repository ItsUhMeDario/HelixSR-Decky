#pragma once

#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>

namespace helixsr::cmd {

enum class CommandAction : uint8_t {
    None = 0,
    Apply = 1,
    ToggleOverlay = 2,
};

struct BridgeCommand {
    uint64_t seq = 0;
    bool has_seq = false;
    CommandAction action = CommandAction::None;

    bool has_override_sharpness = false;
    bool override_sharpness = false;

    bool has_sharpness = false;
    float sharpness = 0.0f;

    bool has_pause_fg_in_menu = false;
    bool pause_fg_in_menu = false;

    bool has_dx11_upscaler = false;
    int32_t dx11_upscaler = 0;

    bool has_dx12_upscaler = false;
    int32_t dx12_upscaler = 0;
    bool has_dx12_custom = false;
    char dx12_custom[64] = {};

    bool has_vulkan_upscaler = false;
    int32_t vulkan_upscaler = 0;
    bool has_vulkan_custom = false;
    char vulkan_custom[64] = {};

    bool has_ffx_upscaler_index = false;
    int32_t ffx_upscaler_index = 0;

    bool has_helixsr_dlss = false;
    bool helixsr_dlss = false;

    bool has_dlss_model = false;
    char dlss_model[16] = {};

    bool has_ffx_fg_index = false;
    int32_t ffx_fg_index = 0;

    bool has_fg_enabled = false;
    bool fg_enabled = false;

    bool has_fg_dlssg_override_interp_count = false;
    int32_t fg_dlssg_override_interp_count = 0;

    bool has_fg_dlssg_override_force_dmfg = false;
    bool fg_dlssg_override_force_dmfg = false;

    bool has_fg_dlssg_force_dmfg = false;
    bool fg_dlssg_force_dmfg = false;

    bool has_fg_dlssg_framerate_target_dmfg = false;
    float fg_dlssg_framerate_target_dmfg = 0.0f;
};

namespace detail {

inline char ascii_lower(char c) noexcept {
    return (c >= 'A' && c <= 'Z') ? static_cast<char>(c - 'A' + 'a') : c;
}

inline bool iequals(const char* a, const char* b) noexcept {
    if (!a || !b) {
        return false;
    }
    while (*a && *b) {
        if (ascii_lower(*a) != ascii_lower(*b)) {
            return false;
        }
        ++a;
        ++b;
    }
    return *a == '\0' && *b == '\0';
}

inline void trim_span(const char*& begin, const char*& end) noexcept {
    while (begin < end && (*begin == ' ' || *begin == '\t' || *begin == '\r' || *begin == '\n')) {
        ++begin;
    }
    while (end > begin && (end[-1] == ' ' || end[-1] == '\t' || end[-1] == '\r' || end[-1] == '\n')) {
        --end;
    }
}

inline void strip_quotes(const char*& begin, const char*& end) noexcept {
    if (end - begin >= 2) {
        if ((begin[0] == '"' && end[-1] == '"') || (begin[0] == '\'' && end[-1] == '\'')) {
            ++begin;
            --end;
        }
    }
}

inline bool parse_bool(const char* s, bool& out) noexcept {
    if (iequals(s, "1") || iequals(s, "true") || iequals(s, "yes") || iequals(s, "on")) {
        out = true;
        return true;
    }
    if (iequals(s, "0") || iequals(s, "false") || iequals(s, "no") || iequals(s, "off")) {
        out = false;
        return true;
    }
    return false;
}

inline bool parse_u64(const char* s, uint64_t& out) noexcept {
    if (!s || *s == '\0' || *s == '-') {
        return false;
    }
    char* end = nullptr;
    unsigned long long v = std::strtoull(s, &end, 10);
    if (end == s || *end != '\0') {
        return false;
    }
    out = static_cast<uint64_t>(v);
    return true;
}

inline bool parse_i32(const char* s, int32_t& out) noexcept {
    if (!s || *s == '\0') {
        return false;
    }
    char* end = nullptr;
    long v = std::strtol(s, &end, 10);
    if (end == s || *end != '\0') {
        return false;
    }
    if (v < INT32_MIN || v > INT32_MAX) {
        return false;
    }
    out = static_cast<int32_t>(v);
    return true;
}

inline bool parse_f32(const char* s, float& out) noexcept {
    if (!s || *s == '\0') {
        return false;
    }
    char* end = nullptr;
    float v = std::strtof(s, &end);
    if (end == s || *end != '\0' || !std::isfinite(v)) {
        return false;
    }
    out = v;
    return true;
}

inline bool parse_upscaler_value(const char* s, int32_t& out) noexcept {
    if (parse_i32(s, out)) {
        return true;
    }
    static constexpr const char* kNames[] = {
        "xess", "xess_12", "fsr21", "fsr21_12",
        "fsr22", "fsr22_12", "fsr23", "ffx",
        "fsr31_12", "dlss", "dlss_12", "dlssd",
        "reset",
    };
    for (int32_t i = 0; i < static_cast<int32_t>(sizeof(kNames) / sizeof(kNames[0])); ++i) {
        if (iequals(s, kNames[i])) {
            out = i;
            return true;
        }
    }
    if (iequals(s, "ffx_12")) {
        out = 8;
        return true;
    }
    if (iequals(s, "auto")) {
        out = 12;
        return true;
    }
    return false;
}

inline bool parse_upscaler_or_custom(const char* s,
                                     int32_t& out_code,
                                     bool* out_has_custom,
                                     char* out_custom,
                                     size_t custom_cap) noexcept {
    if (parse_upscaler_value(s, out_code)) {
        if (out_has_custom && out_custom && custom_cap > 0) {
            *out_has_custom = false;
            out_custom[0] = '\0';
        }
        return true;
    }
    if (out_has_custom && out_custom && custom_cap > 0 && s && s[0] != '\0') {
        const size_t len = std::strlen(s);
        if (len < custom_cap) {
            out_code = 7;  // Upscaler::FFX
            *out_has_custom = true;
            std::memcpy(out_custom, s, len + 1);
            return true;
        }
    }
    return false;
}

}  // namespace detail

/**
 * Parse a flat or sectioned INI command buffer into a BridgeCommand struct.
 * Unknown keys and malformed values are ignored without failing the entire command.
 */
inline bool parse_command_ini(const char* buf, size_t len, BridgeCommand& out) noexcept {
    out = BridgeCommand{};
    if (!buf || len == 0) {
        return false;
    }

    size_t pos = 0;
    // Skip UTF-8 BOM if present.
    if (len >= 3 &&
        static_cast<uint8_t>(buf[0]) == 0xEF &&
        static_cast<uint8_t>(buf[1]) == 0xBB &&
        static_cast<uint8_t>(buf[2]) == 0xBF) {
        pos = 3;
    }

    char key_buf[128];
    char val_buf[128];

    while (pos < len) {
        size_t line_end = pos;
        while (line_end < len && buf[line_end] != '\n') {
            ++line_end;
        }

        const char* lb = buf + pos;
        const char* le = buf + line_end;
        detail::trim_span(lb, le);

        pos = (line_end < len) ? (line_end + 1) : len;

        if (lb >= le || *lb == '#' || *lb == ';' || *lb == '[') {
            continue;
        }

        const char* eq = nullptr;
        for (const char* p = lb; p < le; ++p) {
            if (*p == '=') {
                eq = p;
                break;
            }
        }
        if (!eq) {
            continue;
        }

        const char* kb = lb;
        const char* ke = eq;
        detail::trim_span(kb, ke);

        const char* vb = eq + 1;
        const char* ve = le;
        detail::trim_span(vb, ve);
        detail::strip_quotes(vb, ve);

        size_t klen = static_cast<size_t>(ke - kb);
        size_t vlen = static_cast<size_t>(ve - vb);
        if (klen == 0 || klen >= sizeof(key_buf) || vlen >= sizeof(val_buf)) {
            continue;
        }

        std::memcpy(key_buf, kb, klen);
        key_buf[klen] = '\0';
        std::memcpy(val_buf, vb, vlen);
        val_buf[vlen] = '\0';

        if (detail::iequals(key_buf, "seq")) {
            out.has_seq = detail::parse_u64(val_buf, out.seq);
        } else if (detail::iequals(key_buf, "action")) {
            if (detail::iequals(val_buf, "apply")) {
                out.action = CommandAction::Apply;
            } else if (detail::iequals(val_buf, "toggle_overlay")) {
                out.action = CommandAction::ToggleOverlay;
            }
        } else if (detail::iequals(key_buf, "OverrideSharpness")) {
            out.has_override_sharpness = detail::parse_bool(val_buf, out.override_sharpness);
        } else if (detail::iequals(key_buf, "Sharpness")) {
            out.has_sharpness = detail::parse_f32(val_buf, out.sharpness);
        } else if (detail::iequals(key_buf, "HelixSRPauseFGInMenu") ||
                   detail::iequals(key_buf, "PauseFGInMenu")) {
            out.has_pause_fg_in_menu = detail::parse_bool(val_buf, out.pause_fg_in_menu);
        } else if (detail::iequals(key_buf, "Dx11Upscaler")) {
            out.has_dx11_upscaler = detail::parse_upscaler_value(val_buf, out.dx11_upscaler);
        } else if (detail::iequals(key_buf, "Dx12Upscaler")) {
            out.has_dx12_upscaler = detail::parse_upscaler_or_custom(
                val_buf,
                out.dx12_upscaler,
                &out.has_dx12_custom,
                out.dx12_custom,
                sizeof(out.dx12_custom));
        } else if (detail::iequals(key_buf, "VulkanUpscaler")) {
            out.has_vulkan_upscaler = detail::parse_upscaler_or_custom(
                val_buf,
                out.vulkan_upscaler,
                &out.has_vulkan_custom,
                out.vulkan_custom,
                sizeof(out.vulkan_custom));
        } else if (detail::iequals(key_buf, "FfxUpscalerIndex")) {
            out.has_ffx_upscaler_index = detail::parse_i32(val_buf, out.ffx_upscaler_index);
        } else if (detail::iequals(key_buf, "HelixSRDlss") ||
                   detail::iequals(key_buf, "HelixSR")) {
            out.has_helixsr_dlss = detail::parse_bool(val_buf, out.helixsr_dlss);
        } else if (detail::iequals(key_buf, "DlssModel")) {
            if (vlen > 0 && vlen < sizeof(out.dlss_model)) {
                std::memcpy(out.dlss_model, val_buf, vlen + 1);
                out.has_dlss_model = true;
            }
        } else if (detail::iequals(key_buf, "FfxFGIndex")) {
            out.has_ffx_fg_index = detail::parse_i32(val_buf, out.ffx_fg_index);
        } else if (detail::iequals(key_buf, "FGEnabled")) {
            out.has_fg_enabled = detail::parse_bool(val_buf, out.fg_enabled);
        } else if (detail::iequals(key_buf, "FGDLSSGOverrideInterpolationCount")) {
            out.has_fg_dlssg_override_interp_count =
                detail::parse_i32(val_buf, out.fg_dlssg_override_interp_count);
        } else if (detail::iequals(key_buf, "FGDLSSGOverrideForceDMFG")) {
            out.has_fg_dlssg_override_force_dmfg =
                detail::parse_bool(val_buf, out.fg_dlssg_override_force_dmfg);
        } else if (detail::iequals(key_buf, "FGDLSSGForceDMFG")) {
            out.has_fg_dlssg_force_dmfg =
                detail::parse_bool(val_buf, out.fg_dlssg_force_dmfg);
        } else if (detail::iequals(key_buf, "FGDLSSGFramerateTargetDMFG")) {
            out.has_fg_dlssg_framerate_target_dmfg =
                detail::parse_f32(val_buf, out.fg_dlssg_framerate_target_dmfg);
        }
    }

    return out.has_seq && out.action != CommandAction::None;
}

}  // namespace helixsr::cmd
