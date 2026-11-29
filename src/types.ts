/**
  * REFramework installation status for RE Engine games.
  */
 export interface ReframeworkStatus {
   state: "absent" | "installed" | "external" | "modified";
   present: boolean;
   managed: boolean;
   tag?: string | null;
   dll_path?: string | null;
 }

/**
 * Core installation and build readiness flags reported by the backend.
 */
export interface CoreReadyFlags {
  hlx_dlss: boolean;
  hlx_fsr4: boolean;
  framegen: boolean;
  preset_k: boolean;
}

/**
 * Persisted build option toggles for HelixSR Core installation/builds.
 */
export interface BuildOptions {
  build_preset_k: boolean;
  no_fg: boolean;
  vulkan: boolean;
  rebuild: boolean;
}

/**
 * Progress state for active download or build operations.
 */
export interface CoreProgressState {
  stage: string;
  percent: number;
  message: string;
}

/**
 * Overall status of HelixSR and HelixSR-Scaler on the system.
 */
export interface CoreStatus {
  ok?: boolean;
  helixsr_version: string | null;
  scaler_version: string | null;
  latest_helixsr_version?: string | null;
  latest_scaler_version?: string | null;
  update_available: boolean;
  ready: CoreReadyFlags;
  patched_count: number;
  building?: boolean;
  build_options?: BuildOptions;
  install_dir?: string;
  error?: string;
}

/**
 * Result returned by `check_for_updates`.
 */
export interface UpdateCheckResult {
  ok: boolean;
  update_available: boolean;
  helixsr_update?: boolean;
  scaler_update?: boolean;
  current_helixsr_version?: string | null;
  latest_helixsr_version?: string | null;
  current_scaler_version?: string | null;
  latest_scaler_version?: string | null;
  error?: string;
}

/**
 * Generic backend action result.
 */
export interface ActionResult {
  ok: boolean;
  message?: string;
  error?: string;
  cancelled?: boolean;
}

/**
 * Upscalers detected in a game's installation directory.
 */
export interface DetectedUpscalers {
  dlss: boolean;
  fsr31: boolean;
  xess: boolean;
  fsr2: boolean;
}

/**
 * Patching method currently installed in a game folder.
 */
export type InstalledWay = "scaler" | "fsr" | null;

/**
 * Supported proxy DLL names for HelixSR-Scaler Method `s`.
 */
export type ProxyDllName = "dxgi.dll" | "winmm.dll" | "version.dll" | "dbghelp.dll";

/**
 * Game metadata and HelixSR inspection state returned by the backend.
 */
export interface SteamGameInfo {
  app_id: number;
  name: string;
  install_dir: string;
  exe_dir: string;
  exe_candidates: string[];
  is_non_steam: boolean;
  launch_options: string;
  installed_way: InstalledWay;
  proxy_dll: string | null;
  detected_upscalers: DetectedUpscalers;
  fsr31_targets: string[];
  anti_cheat: string[];
  anti_cheat_warning?: string | null;
  fg_on?: boolean;
  is_re_engine?: boolean;
  reframework?: ReframeworkStatus;
  compat_note?: string | null;
  preferred_proxy_dll?: string | null;
  required_launch_env?: string[];
  dx11_scaler_bridge?: boolean;
  unsupported_reason?: string | null;
  unmanaged_proxy_warning?: string | null;
  fsr_install_upscaler?: string | null;
}

/**
 * Result returned by `apply_game_method`.
 */
export interface ApplyMethodResult {
  ok: boolean;
  way: "s" | "f" | "r";
  exe_dir: string;
  proxy_dll?: string | null;
  message?: string;
  error?: string;
}

/**
 * Summary returned by `update_all_games`.
 */
export interface UpdateAllResult {
  ok: boolean;
  updated_count: number;
  failed_count: number;
  details?: Array<{
    app_id: number;
    name: string;
    ok: boolean;
    error?: string;
  }>;
  error?: string;
}

/**
 * Live ASI connection state for a running game with HelixSR-Scaler.
 */
export interface LiveState {
  connected: boolean;
  live_supported?: boolean;
  upscaler_active?: boolean;
  api?: string | null;
  backend?: string | null;
  active_backend?: string | null;
  active_model?: string | null;
  fg_active?: boolean;
  overlay_visible?: boolean;
  last_seq?: number;
  last_status?: string;
  last_error?: string;
}

/**
 * INI and live-socket settings payload returned by settings RPCs.
 */
export interface GameSettingsResponse {
  ok: boolean;
  exe_dir: string;
  way: string;
  settings: Record<string, string>;
  live_state: LiveState;
  ini_path?: string;
  live_applied?: boolean;
  live_sent?: boolean;
  restart_required_changed?: boolean;
  fsr_upscaler?: string | null;
  has_helixsr_ini?: boolean;
  preset_k_available?: boolean;
  error?: string;
}

/**
 * Payload emitted on `"download_progress"` backend events.
 */
export interface DownloadProgressEvent {
  stage: string;
  percent: number;
  message: string;
}

/**
 * Payload emitted on `"build_progress"` backend events.
 */
export interface BuildProgressEvent {
  stage: string;
  percent: number;
  message: string;
  done: boolean;
  ok: boolean;
}

/**
 * One-click preset identifiers supported by `apply_preset`.
 */
export type PresetId = "deck_balanced" | "deck_quality";
