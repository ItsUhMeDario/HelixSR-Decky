import { useCallback, useEffect, useRef, useState } from "react";
import { definePlugin } from "@decky/api";
import { DialogButton, Focusable, staticClasses } from "@decky/ui";
import { FaBolt } from "react-icons/fa";
import {
  getCoreStatus,
  onBuildProgress,
  onDownloadProgress,
  setBuildOptions as saveBuildOptions,
} from "./api";
import { CoreSetupView } from "./components/CoreSetupView";
import { GamePatcherSection } from "./components/GamePatcherSection";
import { ScalerSettingsSection } from "./components/ScalerSettingsSection";
import type { BuildOptions, CoreProgressState, CoreStatus, SteamGameInfo } from "./types";
import { getGameSelectionState } from "./utils/gameSelection";

type ActiveTab = "game" | "core";

let cachedActiveTab: ActiveTab = "game";

const DEFAULT_BUILD_OPTIONS: BuildOptions = {
  build_preset_k: false,
  no_fg: true,
  vulkan: false,
  rebuild: false,
};

function HelixSRPluginContent() {
  const [activeTab, setActiveTabState] = useState<ActiveTab>(cachedActiveTab);
  const [focusedTab, setFocusedTab] = useState<ActiveTab | null>(null);
  const [coreStatus, setCoreStatus] = useState<CoreStatus | null>(null);
  const [loadingCore, setLoadingCore] = useState(true);
  const [selectedGame, setSelectedGame] = useState<SteamGameInfo | null>(
    () => getGameSelectionState().activeGame
  );
  const [isSelectedRunning, setIsSelectedRunning] = useState(false);
  const [gamesRefreshSignal, setGamesRefreshSignal] = useState(0);

  const setActiveTab = useCallback((tab: ActiveTab) => {
    cachedActiveTab = tab;
    setActiveTabState(tab);
  }, []);

  const [buildOptions, setBuildOptionsState] = useState<BuildOptions>(DEFAULT_BUILD_OPTIONS);
  const [isBuilding, setIsBuilding] = useState(false);
  const [buildProgress, setBuildProgress] = useState<CoreProgressState | null>(null);
  const [coreNotice, setCoreNotice] = useState<{ text: string; isError?: boolean } | null>(null);

  const hasHydratedBuildOptionsRef = useRef(false);
  const userToggledBuildOptionsRef = useRef(false);
  const isBuildingRef = useRef(isBuilding);
  isBuildingRef.current = isBuilding;

  const refreshCoreStatus = useCallback(async () => {
    setLoadingCore(true);
    try {
      const status = await getCoreStatus();
      setCoreStatus(status);
      if (
        status.build_options &&
        !hasHydratedBuildOptionsRef.current &&
        !userToggledBuildOptionsRef.current
      ) {
        setBuildOptionsState(status.build_options);
        hasHydratedBuildOptionsRef.current = true;
      }
      if (status.building) {
        setIsBuilding(true);
      } else if (status.ok === false && !isBuildingRef.current) {
        setCoreNotice({
          text: status.error || "Failed to query HelixSR backend.",
          isError: true,
        });
      }
    } catch (err) {
      if (!isBuildingRef.current) {
        setCoreNotice({
          text: err instanceof Error ? err.message : "Failed to query HelixSR backend.",
          isError: true,
        });
      }
    } finally {
      setLoadingCore(false);
    }
  }, []);

  useEffect(() => {
    void refreshCoreStatus();
  }, [refreshCoreStatus]);

  useEffect(() => {
    const unsubDownload = onDownloadProgress((ev) => {
      setIsBuilding(true);
      setBuildProgress({
        stage: ev.stage || "Downloading",
        percent: Math.max(0, Math.min(100, Number(ev.percent) || 0)),
        message: ev.message || "",
      });
    });

    const unsubBuild = onBuildProgress((ev) => {
      setBuildProgress({
        stage: ev.stage || "Building",
        percent: Math.max(0, Math.min(100, Number(ev.percent) || 0)),
        message: ev.message || "",
      });
      if (ev.done) {
        setIsBuilding(false);
        setCoreNotice({
          text: ev.ok
            ? ev.message || "HelixSR build completed."
            : ev.message || "HelixSR build failed.",
          isError: !ev.ok,
        });
        void refreshCoreStatus();
      } else {
        setIsBuilding(true);
      }
    });

    return () => {
      unsubDownload();
      unsubBuild();
    };
  }, [refreshCoreStatus]);

  const handleChangeBuildOptions = useCallback((next: BuildOptions) => {
    userToggledBuildOptionsRef.current = true;
    hasHydratedBuildOptionsRef.current = true;
    setBuildOptionsState(next);
    void saveBuildOptions(next);
  }, []);

  const handleGameSelected = useCallback((game: SteamGameInfo | null, isRunning: boolean) => {
    setSelectedGame(game);
    setIsSelectedRunning(isRunning);
  }, []);

  const handleGamesUpdated = useCallback(async () => {
    setGamesRefreshSignal((n) => n + 1);
  }, []);

  const coreInstalled = Boolean(coreStatus?.helixsr_version || coreStatus?.scaler_version);

  const renderTabButton = (id: ActiveTab, label: string) => {
    const active = activeTab === id;
    const focused = focusedTab === id;
    const domFocusProps = {
      onFocus: () => setFocusedTab(id),
      onBlur: () => setFocusedTab((prev) => (prev === id ? null : prev)),
      onMouseEnter: () => setFocusedTab(id),
      onMouseLeave: () => setFocusedTab((prev) => (prev === id ? null : prev)),
    } as Record<string, () => void>;

    const backgroundColor = focused
      ? "#ffffff"
      : active
      ? "#1a9fff"
      : "rgba(255, 255, 255, 0.10)";
    const color = focused ? "#1a1c20" : active ? "#ffffff" : "#dcdedf";
    const fontWeight = focused ? (active ? 700 : 600) : active ? 700 : 500;
    const boxShadow = focused && active ? "0 0 0 2px #1a9fff" : "none";

    return (
      <DialogButton
        key={id}
        onClick={() => setActiveTab(id)}
        {...domFocusProps}
        style={{
          flex: 1,
          minWidth: 0,
          padding: "7px 8px",
          fontSize: "13px",
          fontWeight,
          backgroundColor,
          color,
          boxShadow,
          whiteSpace: "nowrap",
          overflow: "hidden",
          textOverflow: "ellipsis",
          boxSizing: "border-box",
        }}
      >
        {label}
      </DialogButton>
    );
  };

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        width: "100%",
        maxWidth: "100%",
        boxSizing: "border-box",
        overflowX: "hidden",
      }}
    >
      <Focusable
        flow-children="horizontal"
        style={{
          display: "flex",
          gap: "6px",
          padding: "8px 12px 4px",
          width: "100%",
          boxSizing: "border-box",
        }}
      >
        {renderTabButton("game", "Game")}
        {renderTabButton("core", `HelixSR Core${coreStatus?.update_available ? " •" : ""}`)}
      </Focusable>

      {activeTab === "game" ? (
        <>
          <GamePatcherSection
            coreInstalled={coreInstalled}
            refreshSignal={gamesRefreshSignal}
            onGameSelected={handleGameSelected}
            onCoreCountChanged={refreshCoreStatus}
          />
          {selectedGame && selectedGame.installed_way && (
            <ScalerSettingsSection game={selectedGame} isRunning={isSelectedRunning} />
          )}
        </>
      ) : (
        <CoreSetupView
          status={coreStatus}
          loading={loadingCore}
          onRefreshStatus={refreshCoreStatus}
          onGamesUpdated={handleGamesUpdated}
          buildOptions={buildOptions}
          onChangeBuildOptions={handleChangeBuildOptions}
          isBuilding={isBuilding}
          setIsBuilding={setIsBuilding}
          progress={buildProgress}
          setProgress={setBuildProgress}
          notice={coreNotice}
          setNotice={setCoreNotice}
        />
      )}
    </div>
  );
}

export default definePlugin(() => {
  return {
    name: "HelixSR",
    titleView: <div className={staticClasses.Title}>HelixSR</div>,
    icon: <FaBolt />,
    alwaysRender: true,
    content: <HelixSRPluginContent />,
    onDismount() {
      // Component-level event listeners and polling intervals clean up on unmount.
    },
  };
});
