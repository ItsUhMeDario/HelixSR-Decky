import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuickAccessVisible } from "@decky/api";
import {
  ButtonItem,
  PanelSection,
  PanelSectionRow,
  Router,
  type SingleDropdownOption,
} from "@decky/ui";
import { GuardedDropdownItem } from "./GuardedDropdownItem";
import { applyGameMethod, inspectGame, installReframework, listSteamGames, removeReframework, setSelectedGame } from "../api";
import type { ProxyDllName, SteamGameInfo } from "../types";
import {
  commitInspectedGame,
  getGameSelectionState,
  getRememberedExeDir,
  getSelectionEpoch,
  recordExeDirOverride,
  recordManualGameSelection,
  recordProxyDllChoice,
  resolveProxyDllForGame,
  resolveTargetGame,
  setCachedGamesList,
} from "../utils/gameSelection";
import {
  copyTextToClipboard,
  hasDllOverride,
  hasUnsafeShellSyntax,
  mergeWineDllOverrides,
  readLiveSteamLaunchOptions,
  removeWineDllOverrides,
  setSteamLaunchOptions,
} from "../utils/launchOptions";

export interface GamePatcherSectionProps {
  coreInstalled: boolean;
  refreshSignal?: number;
  onGameSelected: (game: SteamGameInfo | null, isRunning: boolean) => void;
  onCoreCountChanged?: () => Promise<void>;
}

const PROXY_DLL_OPTIONS: SingleDropdownOption[] = [
  { data: "dxgi.dll", label: "dxgi.dll (Default)" },
  { data: "winmm.dll", label: "winmm.dll" },
  { data: "version.dll", label: "version.dll" },
  { data: "dbghelp.dll", label: "dbghelp.dll" },
];

function getRunningAppId(): number | null {
  const raw = Router.MainRunningApp?.appid;
  if (raw === undefined || raw === null) {
    return null;
  }
  const normalized = Number(raw);
  return Number.isFinite(normalized) && normalized > 0 ? normalized : null;
}

function formatCandidateLabel(candidate: string, installDir: string): string {
  if (!installDir) {
    return candidate;
  }
  if (candidate === installDir) {
    return ". (Root)";
  }
  if (candidate.startsWith(installDir + "/")) {
    return candidate.slice(installDir.length + 1);
  }
  return candidate;
}

function UpscalerPill({ label, detected }: { label: string; detected: boolean }) {
  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        padding: "2px 7px",
        borderRadius: "10px",
        fontSize: "11px",
        fontWeight: 600,
        backgroundColor: detected ? "rgba(26, 159, 255, 0.2)" : "rgba(255, 255, 255, 0.06)",
        color: detected ? "#7cc7ff" : "#727880",
        border: `1px solid ${detected ? "rgba(124, 199, 255, 0.45)" : "rgba(255, 255, 255, 0.1)"}`,
      }}
    >
      {label}
    </span>
  );
}

function useSafeQuickAccessVisible(): boolean {
  return typeof useQuickAccessVisible === "function" ? useQuickAccessVisible() : true;
}

/**
 * Game selector, upscaler/anti-cheat inspector, and HelixSR patch/remove controls.
 */
export function GamePatcherSection({
  coreInstalled,
  refreshSignal = 0,
  onGameSelected,
  onCoreCountChanged,
}: GamePatcherSectionProps) {
  const qamVisible = useSafeQuickAccessVisible();
  const prevQamVisibleRef = useRef(qamVisible);
  const initialStore = getGameSelectionState();

  const [games, setGames] = useState<SteamGameInfo[]>(() => initialStore.games);
  const [selectedAppId, setSelectedAppId] = useState<number | null>(
    () => initialStore.selectedAppId
  );
  const [activeGame, setActiveGame] = useState<SteamGameInfo | null>(
    () => initialStore.activeGame
  );
  const [proxyDll, setProxyDll] = useState<ProxyDllName>(() =>
    resolveProxyDllForGame(initialStore.activeGame)
  );
  const [loadingList, setLoadingList] = useState(() => initialStore.games.length === 0);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ text: string; isError?: boolean } | null>(null);

  const runningAppId = getRunningAppId();

  const updateActiveGame = useCallback(
    (game: SteamGameInfo | null) => {
      getGameSelectionState().activeGame = game;
      setActiveGame(game);
      if (game) {
        setProxyDll(resolveProxyDllForGame(game));
      } else {
        setProxyDll("dxgi.dll");
      }
      const currentRunningId = getRunningAppId();
      const isRunning = Boolean(
        game && currentRunningId !== null && game.app_id === currentRunningId
      );
      onGameSelected(game, isRunning);
    },
    [onGameSelected]
  );

  const loadGames = useCallback(
    async (forceRefresh = false) => {
      const reqEpoch = getSelectionEpoch();
      const showSpinner = forceRefresh || getGameSelectionState().games.length === 0;
      if (showSpinner) {
        setLoadingList(true);
      }
      try {
        const res = await listSteamGames(forceRefresh);
        if (!res.ok) {
          if (getSelectionEpoch() === reqEpoch) {
            setNotice({ text: res.error || "Failed to list Steam games.", isError: true });
            setCachedGamesList([]);
            setGames([]);
            updateActiveGame(null);
          }
          return;
        }

        const list = res.games || [];
        setCachedGamesList(list);
        setGames(list);

        if (getSelectionEpoch() !== reqEpoch) {
          return;
        }

        const target = resolveTargetGame({
          games: list,
          persistedAppId: res.selected_app_id ?? null,
          runningAppId: getRunningAppId(),
        });

        if (!target) {
          setSelectedAppId(null);
          updateActiveGame(null);
          return;
        }

        setSelectedAppId(target.app_id);
        const cachedActive = getGameSelectionState().activeGame;
        const optimistic =
          cachedActive && cachedActive.app_id === target.app_id ? cachedActive : target;
        updateActiveGame(optimistic);

        try {
          const exeOverride = getRememberedExeDir(target.app_id) || target.exe_dir || null;
          const inspected = await inspectGame(target.app_id, exeOverride, forceRefresh);
          if (getSelectionEpoch() !== reqEpoch) {
            return;
          }
          if (inspected.ok && inspected.game) {
            const nextGames = commitInspectedGame(inspected.game);
            setGames(nextGames);
            updateActiveGame(inspected.game);
          }
        } catch {
          // Keep optimistic entry if inspection fails transiently.
        }
      } catch (err) {
        if (getSelectionEpoch() === reqEpoch) {
          setNotice({
            text: err instanceof Error ? err.message : "Failed to load games.",
            isError: true,
          });
        }
      } finally {
        setLoadingList(false);
      }
    },
    [updateActiveGame]
  );

  useEffect(() => {
    void loadGames(false);
  }, [loadGames, refreshSignal]);

  useEffect(() => {
    const wasVisible = prevQamVisibleRef.current;
    prevQamVisibleRef.current = qamVisible;
    if (qamVisible && !wasVisible) {
      const currentRunningId = getRunningAppId();
      if (
        currentRunningId !== null &&
        currentRunningId !== getGameSelectionState().lastAutoSelectedRunningAppId
      ) {
        void loadGames(false);
      }
    }
  }, [qamVisible, loadGames]);

  const handleSelectGame = async (option: SingleDropdownOption) => {
    const appId = Number(option.data);
    if (!Number.isFinite(appId) || appId <= 0) {
      return;
    }
    const { epoch, optimisticGame } = recordManualGameSelection(appId);
    setSelectedAppId(appId);
    if (optimisticGame) {
      updateActiveGame(optimisticGame);
    }
    setNotice(null);
    setBusyAction("inspect");
    void setSelectedGame(appId).catch(() => undefined);

    try {
      const res = await inspectGame(appId, getRememberedExeDir(appId));
      if (getSelectionEpoch() !== epoch) {
        return;
      }
      if (res.ok && res.game) {
        const nextGames = commitInspectedGame(res.game);
        setGames(nextGames);
        updateActiveGame(res.game);
      } else {
        const fallback =
          getGameSelectionState().games.find((g) => g.app_id === appId) ?? null;
        updateActiveGame(fallback);
        if (res.error) {
          setNotice({ text: res.error, isError: true });
        }
      }
    } catch (err) {
      if (getSelectionEpoch() === epoch) {
        setNotice({
          text: err instanceof Error ? err.message : "Failed to inspect game.",
          isError: true,
        });
      }
    } finally {
      if (getSelectionEpoch() === epoch) {
        setBusyAction(null);
      }
    }
  };

  const handleSelectExeDir = async (option: SingleDropdownOption) => {
    if (!activeGame) {
      return;
    }
    const appId = activeGame.app_id;
    const exeDir = String(option.data);
    const epoch = recordExeDirOverride(appId, exeDir);
    setNotice(null);
    setBusyAction("inspect");
    try {
      const res = await inspectGame(appId, exeDir);
      if (getSelectionEpoch() !== epoch) {
        return;
      }
      if (res.ok && res.game) {
        const nextGames = commitInspectedGame(res.game);
        setGames(nextGames);
        updateActiveGame(res.game);
      } else {
        setNotice({ text: res.error || "Failed to inspect folder.", isError: true });
      }
    } catch (err) {
      if (getSelectionEpoch() === epoch) {
        setNotice({
          text: err instanceof Error ? err.message : "Failed to inspect folder.",
          isError: true,
        });
      }
    } finally {
      if (getSelectionEpoch() === epoch) {
        setBusyAction(null);
      }
    }
  };

  const refreshCurrentGame = async (appId: number, exeDir: string) => {
    const inspected = await inspectGame(appId, exeDir);
    if (inspected.ok && inspected.game) {
      const updated = inspected.game;
      const nextGames = commitInspectedGame(updated);
      setGames(nextGames);
      updateActiveGame(updated);
    }
    if (onCoreCountChanged) {
      await onCoreCountChanged();
    }
  };

  const handleInstallReframework = async () => {
    if (!activeGame) {
      return;
    }
    setNotice(null);
    setBusyAction("reframework");
    try {
      const res = await installReframework(activeGame.exe_dir, activeGame.app_id);
      if (!res.ok) {
        setNotice({ text: res.error || "Failed to install REFramework.", isError: true });
        return;
      }
      await refreshCurrentGame(activeGame.app_id, activeGame.exe_dir);
      setNotice({ text: res.message || "REFramework installed successfully." });
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : "Failed to install REFramework.",
        isError: true,
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handleRemoveReframework = async () => {
    if (!activeGame) {
      return;
    }
    setNotice(null);
    setBusyAction("reframework");
    try {
      const res = await removeReframework(activeGame.exe_dir, activeGame.app_id);
      if (!res.ok) {
        setNotice({ text: res.error || "Failed to remove REFramework.", isError: true });
        return;
      }
      await refreshCurrentGame(activeGame.app_id, activeGame.exe_dir);
      setNotice({ text: res.message || "REFramework removed successfully." });
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : "Failed to remove REFramework.",
        isError: true,
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handleAddDinputOverride = async () => {
    if (!activeGame) {
      return;
    }
    const liveOpts = await readLiveSteamLaunchOptions(
      activeGame.app_id,
      activeGame.launch_options ?? ""
    );
    const merged = mergeWineDllOverrides(liveOpts, "dinput8.dll");
    const ok = await setSteamLaunchOptions(activeGame.app_id, merged);
    if (ok) {
      await refreshCurrentGame(activeGame.app_id, activeGame.exe_dir);
      setNotice({ text: "Added dinput8=n,b override to launch options." });
    } else {
      setNotice({ text: "Failed to update launch options with dinput8 override.", isError: true });
    }
  };

  const handleApplyMethod = async (way: "s" | "f" | "r") => {
    if (!activeGame || activeGame.unsupported_reason) {
      return;
    }
    setNotice(null);
    setBusyAction(way);

    try {
      const liveOpts = await readLiveSteamLaunchOptions(
        activeGame.app_id,
        activeGame.launch_options ?? ""
      );
      if (hasUnsafeShellSyntax(liveOpts)) {
        setNotice({
          text: "Unsafe shell syntax detected in launch options. Auto-overwrite skipped; please use Copy Launch Options.",
          isError: true,
        });
        setBusyAction(null);
        return;
      }

      const selectedProxy = way === "s" ? proxyDll : undefined;
      const fgOn = way === "s" ? false : undefined;
      const res = await applyGameMethod(
        activeGame.app_id,
        activeGame.exe_dir,
        way,
        selectedProxy,
        fgOn
      );

      if (!res.ok) {
        setNotice({ text: res.error || res.message || "Operation failed.", isError: true });
        return;
      }

      let updatedLaunchOptions = liveOpts;
      let launchOptsUpdated = false;
      const requiredEnv = activeGame.required_launch_env ?? [];

      if (way === "s") {
        const merged = mergeWineDllOverrides(updatedLaunchOptions, proxyDll, requiredEnv);
        if (merged !== updatedLaunchOptions) {
          launchOptsUpdated = await setSteamLaunchOptions(activeGame.app_id, merged);
          if (launchOptsUpdated) {
            updatedLaunchOptions = merged;
          }
        }
      } else if (way === "r") {
        const dllToRemove = activeGame.proxy_dll || proxyDll || "dxgi.dll";
        const cleaned = removeWineDllOverrides(updatedLaunchOptions, dllToRemove, requiredEnv);
        if (cleaned !== updatedLaunchOptions) {
          launchOptsUpdated = await setSteamLaunchOptions(activeGame.app_id, cleaned);
          if (launchOptsUpdated) {
            updatedLaunchOptions = cleaned;
          }
        }
      }

      await refreshCurrentGame(activeGame.app_id, activeGame.exe_dir);

      const defaultMsgs: Record<"s" | "f" | "r", string> = {
        s: `Applied HelixSR Scaler (${proxyDll}).`,
        f: "Applied FSR 3.1 Drop-in.",
        r: "Removed HelixSR from game.",
      };
      const baseMsg = res.message || defaultMsgs[way];
      setNotice({
        text: launchOptsUpdated ? `${baseMsg} Launch options updated.` : baseMsg,
      });
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : "Failed to apply HelixSR.",
        isError: true,
      });
    } finally {
      setBusyAction(null);
    }
  };

  const gameOptions = useMemo<SingleDropdownOption[]>(() => {
    return games.map((g) => {
      const tags: string[] = [];
      if (runningAppId !== null && g.app_id === runningAppId) {
        tags.push("Running");
      }
      if (g.is_non_steam) {
        tags.push("Non-Steam");
      }
      if (g.installed_way === "scaler") {
        tags.push("Scaler");
      } else if (g.installed_way === "fsr") {
        tags.push("FSR 3.1");
      }
      const suffix = tags.length > 0 ? ` [${tags.join(" · ")}]` : "";
      return {
        data: String(g.app_id),
        label: `${g.name}${suffix}`,
      };
    });
  }, [games, runningAppId]);

  const exeCandidateOptions = useMemo<SingleDropdownOption[]>(() => {
    if (!activeGame) {
      return [];
    }
    return activeGame.exe_candidates.map((dir) => ({
      data: dir,
      label: formatCandidateLabel(dir, activeGame.install_dir),
    }));
  }, [activeGame]);

  const antiCheatList = useMemo(() => {
    if (!activeGame) {
      return [];
    }
    return Array.isArray(activeGame.anti_cheat) ? activeGame.anti_cheat : [];
  }, [activeGame]);

  const statusBadge = useMemo(() => {
    if (!activeGame || !activeGame.installed_way) {
      return {
        label: "Not Installed",
        bg: "rgba(255, 255, 255, 0.08)",
        border: "rgba(255, 255, 255, 0.16)",
        color: "#b8bcbf",
      };
    }
    if (activeGame.installed_way === "scaler") {
      return {
        label: `HelixSR Scaler${activeGame.proxy_dll ? ` (${activeGame.proxy_dll})` : ""}`,
        bg: "rgba(76, 175, 80, 0.2)",
        border: "rgba(129, 199, 132, 0.5)",
        color: "#81c784",
      };
    }
    return {
      label: "FSR 3.1 Drop-in",
      bg: "rgba(26, 159, 255, 0.2)",
      border: "rgba(124, 199, 255, 0.5)",
      color: "#82c8ff",
    };
  }, [activeGame]);

  const isBusy = loadingList || busyAction !== null;
  const fsr31Available = Boolean(activeGame && activeGame.fsr31_targets.length > 0);
  const canRemove = Boolean(activeGame && activeGame.installed_way);
  const expectedLaunchOptions = useMemo(() => {
    if (!activeGame || (activeGame.installed_way !== "scaler" && !proxyDll)) {
      return "";
    }
    return mergeWineDllOverrides(
      activeGame.launch_options ?? "",
      activeGame.proxy_dll || proxyDll || "dxgi.dll",
      activeGame.required_launch_env ?? []
    );
  }, [activeGame, proxyDll]);

  const handleCopyLaunchOptions = async () => {
    if (!expectedLaunchOptions) {
      return;
    }
    const copied = await copyTextToClipboard(expectedLaunchOptions);
    setNotice({
      text: copied
        ? "Launch options copied to clipboard."
        : "Unable to copy launch options automatically.",
      isError: !copied,
    });
  };

  return (
    <PanelSection title="Game Patcher">
      <PanelSectionRow>
        <GuardedDropdownItem
          key={gameOptions.length > 0 ? "loaded" : "loading"}
          label="Game"
          strDefaultLabel={loadingList ? "Loading games..." : "Select a game"}
          rgOptions={gameOptions}
          selectedOption={selectedAppId !== null ? String(selectedAppId) : undefined}
          disabled={loadingList || gameOptions.length === 0}
          onChange={handleSelectGame}
        />
      </PanelSectionRow>

      {activeGame && (
        <>
          {activeGame.unsupported_reason && (
            <PanelSectionRow>
              <div
                style={{
                  width: "100%",
                  maxWidth: "100%",
                  boxSizing: "border-box",
                  padding: "8px 10px",
                  borderRadius: "6px",
                  backgroundColor: "rgba(229, 57, 53, 0.16)",
                  border: "1px solid rgba(229, 57, 53, 0.45)",
                  color: "#ff8a80",
                  fontSize: "12px",
                  lineHeight: 1.4,
                  overflowWrap: "anywhere",
                  wordBreak: "break-word",
                }}
              >
                <strong>Unsupported Game</strong>
                <div>{activeGame.unsupported_reason}</div>
              </div>
            </PanelSectionRow>
          )}

          {activeGame.compat_note && (
            <PanelSectionRow>
              <div
                style={{
                  width: "100%",
                  maxWidth: "100%",
                  boxSizing: "border-box",
                  padding: "8px 10px",
                  borderRadius: "6px",
                  backgroundColor: "rgba(26, 159, 255, 0.15)",
                  border: "1px solid rgba(124, 199, 255, 0.4)",
                  color: "#82c8ff",
                  fontSize: "12px",
                  lineHeight: 1.4,
                  overflowWrap: "anywhere",
                  wordBreak: "break-word",
                }}
              >
                <strong>Compatibility Note</strong>
                <div>{activeGame.compat_note}</div>
              </div>
            </PanelSectionRow>
          )}

          {activeGame.unmanaged_proxy_warning && (
            <PanelSectionRow>
              <div
                style={{
                  width: "100%",
                  maxWidth: "100%",
                  boxSizing: "border-box",
                  padding: "8px 10px",
                  borderRadius: "6px",
                  backgroundColor: "rgba(255, 167, 38, 0.16)",
                  border: "1px solid rgba(255, 167, 38, 0.5)",
                  color: "#ffcc80",
                  fontSize: "12px",
                  lineHeight: 1.4,
                  overflowWrap: "anywhere",
                  wordBreak: "break-word",
                }}
              >
                <strong>Proxy Warning</strong>
                <div>{activeGame.unmanaged_proxy_warning}</div>
              </div>
            </PanelSectionRow>
          )}

          {activeGame.is_re_engine && (
            <PanelSectionRow>
              <div
                style={{
                  display: "flex",
                  flexDirection: "column",
                  gap: "8px",
                  padding: "6px 0",
                  width: "100%",
                  maxWidth: "100%",
                  boxSizing: "border-box",
                }}
              >
                <div
                  style={{
                    display: "flex",
                    flexWrap: "wrap",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: "6px",
                    minWidth: 0,
                  }}
                >
                  <span style={{ fontSize: "12px", color: "#9aa0a6" }}>REFramework (RE Engine)</span>
                  <span
                    style={{
                      padding: "2px 8px",
                      borderRadius: "10px",
                      fontSize: "11px",
                      fontWeight: 600,
                      maxWidth: "100%",
                      boxSizing: "border-box",
                      backgroundColor: activeGame.reframework?.present
                        ? "rgba(76, 175, 80, 0.2)"
                        : "rgba(255, 255, 255, 0.08)",
                      border: `1px solid ${
                        activeGame.reframework?.present
                          ? "rgba(129, 199, 132, 0.5)"
                          : "rgba(255, 255, 255, 0.16)"
                      }`,
                      color: activeGame.reframework?.present ? "#81c784" : "#b8bcbf",
                    }}
                  >
                    {activeGame.reframework?.state === "installed"
                      ? "Installed"
                      : activeGame.reframework?.state === "external"
                        ? "External dinput8.dll Kept"
                        : activeGame.reframework?.state === "modified"
                          ? "Modified"
                          : "Not Installed"}
                  </span>
                </div>
                {activeGame.reframework?.state !== "external" &&
                activeGame.reframework?.state !== "modified" ? (
                  <ButtonItem
                    layout="below"
                    disabled={isBusy || !coreInstalled}
                    onClick={() =>
                      void (activeGame.reframework?.present
                        ? handleRemoveReframework()
                        : handleInstallReframework())
                    }
                  >
                    {activeGame.reframework?.present
                      ? "Remove REFramework"
                      : "Install REFramework (dinput8.dll)"}
                  </ButtonItem>
                ) : null}
                {activeGame.reframework?.present &&
                  !hasDllOverride(activeGame.launch_options ?? "", "dinput8.dll") && (
                    <ButtonItem
                      layout="below"
                      disabled={isBusy}
                      onClick={() => void handleAddDinputOverride()}
                    >
                      Add dinput8=n,b Override
                    </ButtonItem>
                  )}
                <div
                  style={{
                    fontSize: "11px",
                    color: "#9aa0a6",
                    lineHeight: 1.3,
                    overflowWrap: "anywhere",
                    wordBreak: "break-word",
                  }}
                >
                  REFramework and Scaler both use Insert by default; rebind REFramework&apos;s Menu Key to
                  Home if mapping L4 = Insert.
                </div>
              </div>
            </PanelSectionRow>
          )}
          <PanelSectionRow>
            <div
              style={{
                display: "flex",
                flexDirection: "column",
                gap: "8px",
                padding: "4px 0 8px",
                width: "100%",
                maxWidth: "100%",
                boxSizing: "border-box",
              }}
            >
              <div
                style={{
                  display: "flex",
                  flexWrap: "wrap",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: "6px",
                  minWidth: 0,
                }}
              >
                <span style={{ fontSize: "12px", color: "#9aa0a6" }}>Status</span>
                <span
                  style={{
                    padding: "2px 8px",
                    borderRadius: "10px",
                    fontSize: "11px",
                    fontWeight: 600,
                    maxWidth: "100%",
                    boxSizing: "border-box",
                    overflowWrap: "anywhere",
                    backgroundColor: statusBadge.bg,
                    border: `1px solid ${statusBadge.border}`,
                    color: statusBadge.color,
                  }}
                >
                  {statusBadge.label}
                </span>
              </div>

              <div style={{ display: "flex", flexWrap: "wrap", gap: "6px" }}>
                <UpscalerPill label="DLSS" detected={activeGame.detected_upscalers.dlss} />
                <UpscalerPill label="FSR 3.1" detected={activeGame.detected_upscalers.fsr31} />
                <UpscalerPill label="XeSS" detected={activeGame.detected_upscalers.xess} />
                <UpscalerPill label="FSR 2" detected={activeGame.detected_upscalers.fsr2} />
              </div>
            </div>
          </PanelSectionRow>

          {(antiCheatList.length > 0 || activeGame.anti_cheat_warning) && (
            <PanelSectionRow>
              <div
                style={{
                  width: "100%",
                  maxWidth: "100%",
                  boxSizing: "border-box",
                  padding: "8px 10px",
                  borderRadius: "6px",
                  backgroundColor: "rgba(255, 167, 38, 0.16)",
                  border: "1px solid rgba(255, 167, 38, 0.5)",
                  color: "#ffcc80",
                  fontSize: "12px",
                  lineHeight: 1.4,
                  overflowWrap: "anywhere",
                  wordBreak: "break-word",
                }}
              >
                <strong>Anti-Cheat Detected</strong>
                <div>
                  {activeGame.anti_cheat_warning ||
                    `Detected: ${antiCheatList.join(", ")}. Avoid injecting DLLs in online multiplayer modes.`}
                </div>
              </div>
            </PanelSectionRow>
          )}

          {activeGame.exe_candidates.length > 1 && (
            <PanelSectionRow>
              <GuardedDropdownItem
                label="Executable Folder"
                rgOptions={exeCandidateOptions}
                selectedOption={activeGame.exe_dir}
                disabled={isBusy}
                onChange={handleSelectExeDir}
              />
            </PanelSectionRow>
          )}

          <PanelSectionRow>
            <GuardedDropdownItem
              label="Proxy DLL"
              description="Used by HelixSR Scaler"
              rgOptions={PROXY_DLL_OPTIONS}
              selectedOption={proxyDll}
              disabled={isBusy}
              onChange={(opt) => {
                const nextProxy = String(opt.data) as ProxyDllName;
                setProxyDll(nextProxy);
                if (activeGame) {
                  recordProxyDllChoice(activeGame.app_id, nextProxy);
                }
              }}
            />
          </PanelSectionRow>

          {!coreInstalled && (
            <PanelSectionRow>
              <div
                style={{
                  width: "100%",
                  maxWidth: "100%",
                  boxSizing: "border-box",
                  padding: "8px 10px",
                  borderRadius: "6px",
                  backgroundColor: "rgba(255, 167, 38, 0.14)",
                  border: "1px solid rgba(255, 167, 38, 0.4)",
                  color: "#ffcc80",
                  fontSize: "12px",
                  lineHeight: 1.35,
                  overflowWrap: "anywhere",
                  wordBreak: "break-word",
                }}
              >
                HelixSR Core is not installed yet. Switch to the HelixSR Core tab to install first.
              </div>
            </PanelSectionRow>
          )}

          <PanelSectionRow>
            <ButtonItem
              layout="below"
              disabled={isBusy || !coreInstalled || Boolean(activeGame?.unsupported_reason)}
              onClick={() => handleApplyMethod("s")}
            >
              {busyAction === "s" ? "Applying HelixSR Scaler..." : "Apply HelixSR Scaler"}
            </ButtonItem>
          </PanelSectionRow>

          <PanelSectionRow>
            <ButtonItem
              layout="below"
              description={
                fsr31Available
                  ? `Targets: ${activeGame.fsr31_targets.length} FSR 3.1 DLL(s) detected`
                  : "No amd_fidelityfx_*.dll found in this folder"
              }
              disabled={isBusy || !coreInstalled || !fsr31Available || Boolean(activeGame?.unsupported_reason)}
              onClick={() => handleApplyMethod("f")}
            >
              {busyAction === "f" ? "Applying FSR 3.1 Drop-in..." : "Apply FSR 3.1 Drop-in"}
            </ButtonItem>
          </PanelSectionRow>

          {canRemove && (
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={isBusy}
                onClick={() => handleApplyMethod("r")}
              >
                {busyAction === "r" ? "Removing HelixSR..." : "Remove HelixSR"}
              </ButtonItem>
            </PanelSectionRow>
          )}

          {expectedLaunchOptions && (
            <PanelSectionRow>
              <div
                style={{
                  display: "flex",
                  flexDirection: "column",
                  gap: "6px",
                  width: "100%",
                  maxWidth: "100%",
                  boxSizing: "border-box",
                }}
              >
                <ButtonItem
                  layout="below"
                  disabled={isBusy}
                  onClick={handleCopyLaunchOptions}
                >
                  Copy Launch Options
                </ButtonItem>
                <div
                  style={{
                    padding: "6px 8px",
                    borderRadius: "6px",
                    backgroundColor: "rgba(255, 255, 255, 0.05)",
                    border: "1px solid rgba(255, 255, 255, 0.12)",
                    color: "#b8bcbf",
                    fontFamily: "monospace",
                    fontSize: "11px",
                    lineHeight: 1.35,
                    width: "100%",
                    maxWidth: "100%",
                    boxSizing: "border-box",
                    overflowWrap: "anywhere",
                    wordBreak: "break-word",
                  }}
                >
                  {expectedLaunchOptions}
                </div>
              </div>
            </PanelSectionRow>
          )}
        </>
      )}

      {!loadingList && games.length === 0 && (
        <PanelSectionRow>
          <div style={{ fontSize: "12px", color: "#9aa0a6", padding: "6px 0" }}>
            No installed Steam games or Non-Steam shortcuts found.
          </div>
        </PanelSectionRow>
      )}

      <PanelSectionRow>
        <ButtonItem
          layout="below"
          disabled={isBusy}
          onClick={() => void loadGames(true)}
        >
          {loadingList ? "Refreshing..." : "Refresh Game List"}
        </ButtonItem>
      </PanelSectionRow>

      {notice && (
        <PanelSectionRow>
          <div
            style={{
              width: "100%",
              maxWidth: "100%",
              boxSizing: "border-box",
              padding: "8px 10px",
              borderRadius: "6px",
              backgroundColor: notice.isError
                ? "rgba(229, 57, 53, 0.16)"
                : "rgba(76, 175, 80, 0.15)",
              border: `1px solid ${
                notice.isError ? "rgba(229, 57, 53, 0.45)" : "rgba(76, 175, 80, 0.4)"
              }`,
              color: notice.isError ? "#ff8a80" : "#a5d6a7",
              fontSize: "12px",
              lineHeight: 1.35,
              overflowWrap: "anywhere",
              wordBreak: "break-word",
            }}
          >
            {notice.text}
          </div>
        </PanelSectionRow>
      )}
    </PanelSection>
  );
}
