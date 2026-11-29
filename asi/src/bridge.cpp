#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

#include <cstdint>
#include <cstdio>
#include <cstring>

#include "ini_cmd.hpp"
#include "scaler_bindings.hpp"

namespace {

using namespace helixsr;

constexpr size_t kMaxIniBytes = 65536;
constexpr size_t kRelaySize = 64;
constexpr DWORD kPollIntervalMs = 50;
constexpr ULONGLONG kStateFlushIntervalMs = 500;
constexpr uintptr_t kMaxRelayDistance = 0x5FFF0000ULL;  // Within +/- 1.5GB

volatile LONG g_initialized = 0;
volatile LONG g_stopping = 0;

HMODULE g_coreModule = nullptr;
uintptr_t g_coreBase = 0;
bool g_liveSupported = false;

wchar_t g_cmdPath[1024] = {};
wchar_t g_statePath[1024] = {};
wchar_t g_stateTmpPath[1024] = {};

HANDLE g_wakeEvent = nullptr;
HANDLE g_workerThread = nullptr;

SRWLOCK g_cmdLock = SRWLOCK_INIT;
cmd::BridgeCommand g_pendingCmd{};
bool g_hasPendingCmd = false;

SRWLOCK g_stateLock = SRWLOCK_INIT;
scaler::StateSnapshot g_snapshot{};
uint64_t g_lastAppliedSeq = 0;
uint32_t g_frameCounter = 0;

bool build_paths(HMODULE core_mod) noexcept {
    wchar_t mod_path[1024] = {};
    const DWORD len = GetModuleFileNameW(core_mod, mod_path, static_cast<DWORD>(sizeof(mod_path) / sizeof(mod_path[0])));
    if (len == 0 || len >= (sizeof(mod_path) / sizeof(mod_path[0]))) {
        return false;
    }

    DWORD dir_len = len;
    while (dir_len > 0 && mod_path[dir_len - 1] != L'\\' && mod_path[dir_len - 1] != L'/') {
        --dir_len;
    }
    if (dir_len == 0) {
        return false;
    }
    mod_path[dir_len] = L'\0';

    if (swprintf_s(g_cmdPath, L"%ls.helixsr_decky_cmd.ini", mod_path) < 0 ||
        swprintf_s(g_statePath, L"%ls.helixsr_decky_state.json", mod_path) < 0 ||
        swprintf_s(g_stateTmpPath, L"%ls.helixsr_decky_state.json.tmp", mod_path) < 0) {
        return false;
    }
    return true;
}

bool RenderMenuHook() noexcept {
    if (scaler::is_menu_inited(g_coreBase)) {
        cmd::BridgeCommand pending{};
        bool have_cmd = false;

        AcquireSRWLockExclusive(&g_cmdLock);
        if (g_hasPendingCmd) {
            pending = g_pendingCmd;
            g_hasPendingCmd = false;
            have_cmd = true;
        }
        ReleaseSRWLockExclusive(&g_cmdLock);

        if (have_cmd) {
            scaler::apply_command(g_coreBase, pending);
            const scaler::StateSnapshot snap = scaler::capture_snapshot(g_coreBase);

            AcquireSRWLockExclusive(&g_stateLock);
            g_snapshot = snap;
            g_lastAppliedSeq = pending.seq;
            ReleaseSRWLockExclusive(&g_stateLock);

            if (g_wakeEvent) {
                SetEvent(g_wakeEvent);
            }
        } else if ((++g_frameCounter & 0x0Fu) == 0u) {
            if (TryAcquireSRWLockExclusive(&g_stateLock)) {
                g_snapshot = scaler::capture_snapshot(g_coreBase);
                ReleaseSRWLockExclusive(&g_stateLock);
            }
        }
    }

    auto orig_render_menu =
        reinterpret_cast<bool (*)()>(g_coreBase + scaler::kRenderMenuRva);
    return orig_render_menu();
}

void* try_alloc_relay_at(uintptr_t addr, uintptr_t rip_next) noexcept {
    const int64_t diff = static_cast<int64_t>(addr) - static_cast<int64_t>(rip_next);
    if (diff < -static_cast<int64_t>(kMaxRelayDistance) ||
        diff > static_cast<int64_t>(kMaxRelayDistance)) {
        return nullptr;
    }
    return VirtualAlloc(reinterpret_cast<LPVOID>(addr),
                        kRelaySize,
                        MEM_COMMIT | MEM_RESERVE,
                        PAGE_EXECUTE_READWRITE);
}

void* allocate_near_relay(uintptr_t rip_next) noexcept {
    SYSTEM_INFO si{};
    GetSystemInfo(&si);
    const uintptr_t gran = si.dwAllocationGranularity ? si.dwAllocationGranularity : 0x10000ULL;
    const uintptr_t min_user = reinterpret_cast<uintptr_t>(si.lpMinimumApplicationAddress);
    const uintptr_t max_user = reinterpret_cast<uintptr_t>(si.lpMaximumApplicationAddress);

    const uintptr_t up_limit =
        (rip_next + kMaxRelayDistance < max_user) ? (rip_next + kMaxRelayDistance) : max_user;
    const uintptr_t down_limit =
        (rip_next > kMaxRelayDistance + min_user) ? (rip_next - kMaxRelayDistance) : min_user;

    // Search upward from rip_next.
    uintptr_t cursor = (rip_next + gran - 1ULL) & ~(gran - 1ULL);
    while (cursor < up_limit) {
        MEMORY_BASIC_INFORMATION mbi{};
        if (VirtualQuery(reinterpret_cast<LPCVOID>(cursor), &mbi, sizeof(mbi)) == 0) {
            break;
        }
        const uintptr_t region_base = reinterpret_cast<uintptr_t>(mbi.BaseAddress);
        const uintptr_t region_end = region_base + mbi.RegionSize;
        if (mbi.State == MEM_FREE) {
            const uintptr_t cand = (cursor + gran - 1ULL) & ~(gran - 1ULL);
            if (cand >= region_base && cand + kRelaySize <= region_end && cand < up_limit) {
                if (void* mem = try_alloc_relay_at(cand, rip_next)) {
                    return mem;
                }
            }
        }
        if (region_end <= cursor) {
            break;
        }
        cursor = (region_end + gran - 1ULL) & ~(gran - 1ULL);
    }

    // Search downward from rip_next.
    cursor = rip_next & ~(gran - 1ULL);
    while (cursor > down_limit) {
        MEMORY_BASIC_INFORMATION mbi{};
        if (VirtualQuery(reinterpret_cast<LPCVOID>(cursor), &mbi, sizeof(mbi)) == 0) {
            break;
        }
        const uintptr_t region_base = reinterpret_cast<uintptr_t>(mbi.BaseAddress);
        const uintptr_t region_end = region_base + mbi.RegionSize;
        if (mbi.State == MEM_FREE) {
            const uintptr_t cand = cursor & ~(gran - 1ULL);
            if (cand >= region_base && cand + kRelaySize <= region_end && cand >= down_limit) {
                if (void* mem = try_alloc_relay_at(cand, rip_next)) {
                    return mem;
                }
            }
        }
        if (region_base <= down_limit || region_base < gran) {
            break;
        }
        cursor = (region_base - gran) & ~(gran - 1ULL);
    }

    return nullptr;
}

bool patch_rel32_callsite(uintptr_t callsite, uintptr_t relay_addr) noexcept {
    const uintptr_t rip_next = callsite + 5;
    const int64_t rel64 = static_cast<int64_t>(relay_addr) - static_cast<int64_t>(rip_next);
    if (rel64 < INT32_MIN || rel64 > INT32_MAX) {
        return false;
    }
    const int32_t rel32 = static_cast<int32_t>(rel64);

    DWORD old_prot = 0;
    if (!VirtualProtect(reinterpret_cast<LPVOID>(callsite), 5, PAGE_EXECUTE_READWRITE, &old_prot)) {
        return false;
    }

    std::memcpy(reinterpret_cast<void*>(callsite + 1), &rel32, sizeof(rel32));

    DWORD dummy_prot = 0;
    VirtualProtect(reinterpret_cast<LPVOID>(callsite), 5, old_prot, &dummy_prot);
    FlushInstructionCache(GetCurrentProcess(), reinterpret_cast<LPCVOID>(callsite), 5);
    return true;
}

bool install_render_menu_hook(uintptr_t core_base) noexcept {
    if (!scaler::verify_render_menu_callsite(core_base)) {
        return false;
    }

    const uintptr_t callsite_dx = core_base + scaler::kRenderMenuCallsiteDxRva;
    const uintptr_t callsite_ov = core_base + scaler::kRenderMenuCallsiteOverlayRva;

    auto* relay = static_cast<uint8_t*>(allocate_near_relay(callsite_dx + 5));
    if (!relay) {
        return false;
    }

    // Emit: mov rax, <uint64_t(&RenderMenuHook)>; jmp rax
    std::memset(relay, 0xCC, kRelaySize);
    relay[0] = 0x48;
    relay[1] = 0xB8;
    const uint64_t target = reinterpret_cast<uint64_t>(&RenderMenuHook);
    std::memcpy(relay + 2, &target, sizeof(target));
    relay[10] = 0xFF;
    relay[11] = 0xE0;
    FlushInstructionCache(GetCurrentProcess(), relay, kRelaySize);

    const uintptr_t relay_addr = reinterpret_cast<uintptr_t>(relay);
    const int64_t rel64_dx = static_cast<int64_t>(relay_addr) - static_cast<int64_t>(callsite_dx + 5);
    const int64_t rel64_ov = static_cast<int64_t>(relay_addr) - static_cast<int64_t>(callsite_ov + 5);
    if (rel64_dx < INT32_MIN || rel64_dx > INT32_MAX ||
        rel64_ov < INT32_MIN || rel64_ov > INT32_MAX) {
        VirtualFree(relay, 0, MEM_RELEASE);
        return false;
    }

    if (!patch_rel32_callsite(callsite_dx, relay_addr) ||
        !patch_rel32_callsite(callsite_ov, relay_addr)) {
        return false;
    }
    return true;
}

bool read_file_bytes(const wchar_t* path, char* out_buf, size_t max_bytes, size_t& out_len) noexcept {
    out_len = 0;
    HANDLE h = CreateFileW(path,
                           GENERIC_READ,
                           FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           nullptr,
                           OPEN_EXISTING,
                           FILE_ATTRIBUTE_NORMAL,
                           nullptr);
    if (h == INVALID_HANDLE_VALUE) {
        return false;
    }

    LARGE_INTEGER file_size{};
    if (!GetFileSizeEx(h, &file_size) || file_size.QuadPart <= 0 ||
        static_cast<uint64_t>(file_size.QuadPart) > max_bytes) {
        CloseHandle(h);
        return false;
    }

    DWORD total_read = 0;
    const DWORD to_read = static_cast<DWORD>(file_size.QuadPart);
    while (total_read < to_read) {
        DWORD chunk = 0;
        if (!ReadFile(h, out_buf + total_read, to_read - total_read, &chunk, nullptr) || chunk == 0) {
            break;
        }
        total_read += chunk;
    }
    CloseHandle(h);

    if (total_read != to_read) {
        return false;
    }
    out_len = total_read;
    return true;
}

void escape_json_str(const char* in, char* out, size_t out_cap) noexcept {
    if (!out || out_cap == 0) {
        return;
    }
    size_t j = 0;
    if (in) {
        for (size_t i = 0; in[i] != '\0' && j + 1 < out_cap; ++i) {
            const unsigned char c = static_cast<unsigned char>(in[i]);
            if (c < 0x20) {
                continue;
            }
            if (c == '"' || c == '\\') {
                if (j + 2 >= out_cap) {
                    break;
                }
                out[j++] = '\\';
            }
            out[j++] = static_cast<char>(c);
        }
    }
    out[j] = '\0';
}

const char* resolve_active_model(const scaler::StateSnapshot& snap,
                                 char* escaped_buf,
                                 size_t escaped_cap) noexcept {
    if (snap.custom_upscaler[0] != '\0') {
        escape_json_str(snap.custom_upscaler, escaped_buf, escaped_cap);
        return escaped_buf;
    }
    if (snap.active_backend == 7 || snap.active_backend == 8) {
        return (snap.ffx_index <= 0) ? "hlx_fsr4" : "amd_fsr";
    }
    if (snap.active_backend == 9 || snap.active_backend == 10) {
        return cmd::detail::iequals(snap.dlss_model, "k") ? "hlx_dlss_k" : "hlx_dlss";
    }
    return scaler::backend_to_string(snap.active_backend);
}

void write_state_json(bool live_supported,
                      const scaler::StateSnapshot& snap,
                      uint64_t last_seq) noexcept {
    char escaped_model[128] = {};
    const char* active_model =
        live_supported ? resolve_active_model(snap, escaped_model, sizeof(escaped_model))
                       : "unknown";
    char json[768];
    const int n = std::snprintf(
        json,
        sizeof(json),
        "{\n"
        "  \"pid\": %lu,\n"
        "  \"live_supported\": %s,\n"
        "  \"menu_inited\": %s,\n"
        "  \"upscaler_active\": %s,\n"
        "  \"last_seq\": %llu,\n"
        "  \"api\": \"%s\",\n"
        "  \"active_backend\": \"%s\",\n"
        "  \"active_model\": \"%s\"\n"
        "}\n",
        static_cast<unsigned long>(GetCurrentProcessId()),
        live_supported ? "true" : "false",
        (live_supported && snap.menu_inited) ? "true" : "false",
        (live_supported && snap.upscaler_active) ? "true" : "false",
        static_cast<unsigned long long>(last_seq),
        live_supported ? scaler::api_to_string(snap.api) : "unknown",
        live_supported ? scaler::backend_to_string(snap.active_backend) : "unknown",
        active_model);

    if (n <= 0 || static_cast<size_t>(n) >= sizeof(json)) {
        return;
    }

    HANDLE h = CreateFileW(g_stateTmpPath,
                           GENERIC_WRITE,
                           0,
                           nullptr,
                           CREATE_ALWAYS,
                           FILE_ATTRIBUTE_NORMAL,
                           nullptr);
    if (h == INVALID_HANDLE_VALUE) {
        return;
    }

    DWORD written = 0;
    const BOOL ok = WriteFile(h, json, static_cast<DWORD>(n), &written, nullptr);
    CloseHandle(h);

    if (ok && written == static_cast<DWORD>(n)) {
        MoveFileExW(g_stateTmpPath, g_statePath, MOVEFILE_REPLACE_EXISTING);
    }
}

DWORD WINAPI WorkerThreadProc(LPVOID /*param*/) noexcept {
    uint64_t last_queued_seq = 0;

    uint64_t last_written_seq = UINT64_MAX;
    ULONGLONG last_state_write_ms = 0;

    char ini_buf[kMaxIniBytes];

    while (InterlockedCompareExchange(&g_stopping, 0, 0) == 0) {
        if (g_liveSupported) {
            size_t len = 0;
            if (read_file_bytes(g_cmdPath, ini_buf, sizeof(ini_buf), len)) {
                cmd::BridgeCommand parsed{};
                if (cmd::parse_command_ini(ini_buf, len, parsed) &&
                    parsed.seq > 0 &&
                    parsed.seq != last_queued_seq) {
                    AcquireSRWLockExclusive(&g_cmdLock);
                    g_pendingCmd = parsed;
                    g_hasPendingCmd = true;
                    ReleaseSRWLockExclusive(&g_cmdLock);

                    last_queued_seq = parsed.seq;
                }
            }
        }

        scaler::StateSnapshot snap{};
        uint64_t applied_seq = 0;
        if (g_liveSupported) {
            AcquireSRWLockShared(&g_stateLock);
            snap = g_snapshot;
            applied_seq = g_lastAppliedSeq;
            ReleaseSRWLockShared(&g_stateLock);
            if (!snap.menu_inited) {
                snap.menu_inited = scaler::is_menu_inited(g_coreBase);
            }
        }

        const ULONGLONG now_ms = GetTickCount64();
        const bool seq_updated = (applied_seq != last_written_seq);
        const bool interval_elapsed = (now_ms - last_state_write_ms >= kStateFlushIntervalMs);
        if (seq_updated || interval_elapsed) {
            write_state_json(g_liveSupported, snap, applied_seq);
            last_written_seq = applied_seq;
            last_state_write_ms = now_ms;
        }

        if (g_wakeEvent) {
            WaitForSingleObject(g_wakeEvent, kPollIntervalMs);
        } else {
            Sleep(kPollIntervalMs);
        }
    }

    return 0;
}

}  // namespace

extern "C" __declspec(dllexport) void InitializeASI() {
    if (InterlockedCompareExchange(&g_initialized, 1, 0) != 0) {
        return;
    }

    HMODULE core_mod = nullptr;
    if (!GetModuleHandleExW(
            GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_PIN,
            reinterpret_cast<LPCWSTR>(__builtin_return_address(0)),
            &core_mod) ||
        !core_mod) {
        return;
    }

    g_coreModule = core_mod;
    if (!build_paths(core_mod)) {
        return;
    }

    uintptr_t core_base = 0;
    if (helixsr::scaler::verify_core_pe(core_mod, core_base)) {
        g_coreBase = core_base;
        g_liveSupported = install_render_menu_hook(core_base);
    } else {
        g_liveSupported = false;
    }

    g_wakeEvent = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    g_workerThread = CreateThread(nullptr, 0, WorkerThreadProc, nullptr, 0, nullptr);
}

extern "C" __declspec(dllexport) bool PatchResult() {
    // Must return false so OptiScaler does NOT disable spoofing.
    return false;
}

BOOL APIENTRY DllMain(HMODULE hModule, DWORD fdwReason, LPVOID lpvReserved) {
    if (fdwReason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(hModule);
    } else if (fdwReason == DLL_PROCESS_DETACH && lpvReserved == nullptr) {
        InterlockedExchange(&g_stopping, 1);
        if (g_wakeEvent) {
            SetEvent(g_wakeEvent);
        }
        if (g_workerThread) {
            WaitForSingleObject(g_workerThread, 1000);
            CloseHandle(g_workerThread);
            g_workerThread = nullptr;
        }
        if (g_wakeEvent) {
            CloseHandle(g_wakeEvent);
            g_wakeEvent = nullptr;
        }
    }
    return TRUE;
}
