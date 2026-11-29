import type { ProxyDllName, SteamGameInfo } from "../types";

export interface GameSelectionStoreState {
  games: SteamGameInfo[];
  selectedAppId: number | null;
  activeGame: SteamGameInfo | null;
  lastAutoSelectedRunningAppId: number | null;
  proxyDllByAppId: Record<number, ProxyDllName>;
  exeDirByAppId: Record<number, string>;
  selectionEpoch: number;
}

const state: GameSelectionStoreState = {
  games: [],
  selectedAppId: null,
  activeGame: null,
  lastAutoSelectedRunningAppId: null,
  proxyDllByAppId: {},
  exeDirByAppId: {},
  selectionEpoch: 0,
};

function normalizeProxyDll(raw: string | null | undefined): ProxyDllName | null {
  if (!raw) {
    return null;
  }
  const lower = raw.trim().toLowerCase();
  if (
    lower === "dxgi.dll" ||
    lower === "winmm.dll" ||
    lower === "version.dll" ||
    lower === "dbghelp.dll"
  ) {
    return lower;
  }
  return null;
}

/**
 * Return the current module-level game selection store snapshot.
 */
export function getGameSelectionState(): GameSelectionStoreState {
  return state;
}

/**
 * Return the monotonic selection epoch counter used to discard stale async loads.
 */
export function getSelectionEpoch(): number {
  return state.selectionEpoch;
}

/**
 * Increment and return the monotonic selection epoch counter.
 */
export function bumpSelectionEpoch(): number {
  state.selectionEpoch += 1;
  return state.selectionEpoch;
}

/**
 * Update the cached games list at module scope.
 */
export function setCachedGamesList(games: SteamGameInfo[]): void {
  state.games = games;
}

/**
 * Record an explicit user game selection, advancing the epoch and returning any cached match.
 */
export function recordManualGameSelection(appId: number): {
  epoch: number;
  optimisticGame: SteamGameInfo | null;
} {
  state.selectionEpoch += 1;
  state.selectedAppId = appId;
  const optimisticGame =
    state.activeGame?.app_id === appId
      ? state.activeGame
      : (state.games.find((g) => g.app_id === appId) ?? null);
  state.activeGame = optimisticGame;
  return { epoch: state.selectionEpoch, optimisticGame };
}

/**
 * Remember a user-selected executable directory override for an app ID and bump the epoch.
 */
export function recordExeDirOverride(appId: number, exeDir: string): number {
  state.selectionEpoch += 1;
  state.exeDirByAppId[appId] = exeDir;
  return state.selectionEpoch;
}

/**
 * Return the remembered executable directory override for an app ID, if any.
 */
export function getRememberedExeDir(appId: number): string | null {
  return state.exeDirByAppId[appId] ?? null;
}

/**
 * Remember the user's Proxy DLL choice for an app ID.
 */
export function recordProxyDllChoice(appId: number, proxyDll: ProxyDllName): void {
  state.proxyDllByAppId[appId] = proxyDll;
}

/**
 * Resolve the Proxy DLL to display for a game (installed scaler DLL > remembered choice > dxgi.dll).
 */
export function resolveProxyDllForGame(game: SteamGameInfo | null): ProxyDllName {
  if (!game) {
    return "dxgi.dll";
  }
  if (game.installed_way === "scaler") {
    const installedProxy = normalizeProxyDll(game.proxy_dll);
    if (installedProxy) {
      return installedProxy;
    }
  }
  const remembered = state.proxyDllByAppId[game.app_id];
  if (remembered) {
    return remembered;
  }
  const preferred = normalizeProxyDll(game.preferred_proxy_dll);
  if (game.installed_way !== "scaler" && preferred) {
    return preferred;
  }
  return normalizeProxyDll(game.proxy_dll) || preferred || "dxgi.dll";
}

/**
 * Merge a freshly inspected SteamGameInfo into the store's games list and activeGame.
 */
export function commitInspectedGame(game: SteamGameInfo): SteamGameInfo[] {
  let replaced = false;
  const nextGames = state.games.map((g) => {
    if (g.app_id === game.app_id) {
      replaced = true;
      return game;
    }
    return g;
  });
  if (replaced) {
    state.games = nextGames;
  }
  if (state.selectedAppId === game.app_id) {
    state.activeGame = game;
  }
  return state.games;
}

/**
 * Resolve which game should be selected after loading or remounting, preserving manual picks.
 */
export function resolveTargetGame(params: {
  games: SteamGameInfo[];
  persistedAppId?: number | null;
  runningAppId?: number | null;
}): SteamGameInfo | null {
  const { games, persistedAppId, runningAppId } = params;
  if (games.length === 0) {
    state.selectedAppId = null;
    state.activeGame = null;
    return null;
  }

  const runningId =
    runningAppId !== undefined && runningAppId !== null && Number(runningAppId) > 0
      ? Number(runningAppId)
      : null;

  if (runningId === null) {
    state.lastAutoSelectedRunningAppId = null;
  }

  if (runningId !== null && runningId !== state.lastAutoSelectedRunningAppId) {
    state.lastAutoSelectedRunningAppId = runningId;
    const runningMatch = games.find((g) => g.app_id === runningId);
    if (runningMatch) {
      state.selectedAppId = runningMatch.app_id;
      return runningMatch;
    }
  }

  if (state.selectedAppId !== null) {
    const manualMatch = games.find((g) => g.app_id === state.selectedAppId);
    if (manualMatch) {
      return manualMatch;
    }
  }

  if (persistedAppId !== undefined && persistedAppId !== null) {
    const targetId = Number(persistedAppId);
    if (Number.isFinite(targetId) && targetId > 0) {
      const persistedMatch = games.find((g) => g.app_id === targetId);
      if (persistedMatch) {
        state.selectedAppId = persistedMatch.app_id;
        return persistedMatch;
      }
    }
  }

  if (runningId !== null) {
    const runningMatch = games.find((g) => g.app_id === runningId);
    if (runningMatch) {
      state.selectedAppId = runningMatch.app_id;
      return runningMatch;
    }
  }

  state.selectedAppId = games[0].app_id;
  return games[0];
}

/**
 * Reset all module-level game selection state (for unit tests).
 */
export function resetGameSelectionStoreForTests(): void {
  state.games = [];
  state.selectedAppId = null;
  state.activeGame = null;
  state.lastAutoSelectedRunningAppId = null;
  state.proxyDllByAppId = {};
  state.exeDirByAppId = {};
  state.selectionEpoch = 0;
}
