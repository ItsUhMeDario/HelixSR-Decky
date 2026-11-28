import { addEventListener, callable, removeEventListener } from "@decky/api";
import type {
  ActionResult,
  ApplyMethodResult,
  BuildOptions,
  BuildProgressEvent,
  CoreStatus,
  DownloadProgressEvent,
  GameSettingsResponse,
  SteamGameInfo,
  UpdateAllResult,
  UpdateCheckResult,
} from "./types";

/**
 * Fetch installed HelixSR & HelixSR-Scaler versions, ready flags, and patched game count.
 */
export const getCoreStatus = callable<[], CoreStatus>("get_core_status");

/**
 * Check upstream releases for HelixSR and HelixSR-Scaler updates.
 */
export const checkForUpdates = callable<[force: boolean], UpdateCheckResult>("check_for_updates");

/**
 * Download and build HelixSR & HelixSR-Scaler components on the Deck.
 */
export const installAndBuildHelixSR = callable<
  [buildPresetK: boolean, noFg: boolean, vulkan: boolean, rebuild: boolean],
  ActionResult
>("install_and_build_helixsr");

/**
 * Cancel an active HelixSR build process.
 */
export const cancelBuild = callable<[], ActionResult>("cancel_build");

/**
 * Persist HelixSR Core build option toggles to backend settings.json.
 */
export const setBuildOptions = callable<
  [options: BuildOptions],
  ActionResult & { build_options?: BuildOptions }
>("set_build_options");

/**
 * List installed Steam games and Non-Steam shortcuts with HelixSR metadata.
 */
export const listSteamGames = callable<
  [forceRefresh?: boolean],
  { ok: boolean; games: SteamGameInfo[]; selected_app_id?: number | null; error?: string }
>("list_steam_games");

/**
 * Persist the selected game's app ID in backend settings.json.
 */
export const setSelectedGame = callable<
  [appId: number | null],
  ActionResult & { selected_app_id?: number | null }
>("set_selected_game");

/**
 * Inspect a specific game directory (or candidate override) for upscalers and HelixSR state.
 */
export const inspectGame = callable<
  [appId: number, exeDirOverride?: string | null, forceRefresh?: boolean],
  { ok: boolean; game: SteamGameInfo | null; error?: string }
>("inspect_game");

/**
 * Apply (`"s"` / `"f"`) or remove (`"r"`) HelixSR in the target executable directory.
 */
export const applyGameMethod = callable<
  [appId: number, exeDir: string, way: "s" | "f" | "r", proxyDll?: string, fgOn?: boolean],
  ApplyMethodResult
>("apply_game_method");

/**
 * Re-apply core HelixSR updates across all previously patched games.
 */
export const updateAllGames = callable<[], UpdateAllResult>("update_all_games");

/**
 * Read game INI settings and live ASI socket connection state.
 */
export const getGameSettings = callable<[exeDir: string, way?: string], GameSettingsResponse>(
  "get_game_settings"
);

/**
 * Persist INI settings and push live-changeable keys over the ASI socket when connected.
 */
export const updateGameSettings = callable<
  [exeDir: string, updates: Record<string, string>, way?: string],
  GameSettingsResponse
>("update_game_settings");

/**
 * Apply a named HelixSR-Scaler preset (`deck_balanced`, `deck_quality`, `smooth_fg`).
 */
export const applyPreset = callable<[exeDir: string, presetId: string], GameSettingsResponse>(
  "apply_preset"
);

/**
 * Toggle the in-game HelixSR-Scaler overlay (Insert key) via the live ASI socket.
 */
export const toggleInGameOverlay = callable<
  [exeDir: string],
  { ok: boolean; live_sent: boolean; error?: string }
>("toggle_in_game_overlay");

export const DOWNLOAD_PROGRESS_EVENT = "download_progress";
export const BUILD_PROGRESS_EVENT = "build_progress";

/**
 * Subscribe to `"download_progress"` backend events and return an unsubscribe callback.
 */
export function onDownloadProgress(handler: (event: DownloadProgressEvent) => void): () => void {
  const listener = addEventListener<[DownloadProgressEvent]>(DOWNLOAD_PROGRESS_EVENT, handler);
  return () => removeEventListener(DOWNLOAD_PROGRESS_EVENT, listener);
}

/**
 * Subscribe to `"build_progress"` backend events and return an unsubscribe callback.
 */
export function onBuildProgress(handler: (event: BuildProgressEvent) => void): () => void {
  const listener = addEventListener<[BuildProgressEvent]>(BUILD_PROGRESS_EVENT, handler);
  return () => removeEventListener(BUILD_PROGRESS_EVENT, listener);
}
