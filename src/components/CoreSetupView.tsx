import { useState } from "react";
import {
  ButtonItem,
  Field,
  PanelSection,
  PanelSectionRow,
  ProgressBar,
  ToggleField,
} from "@decky/ui";
import {
  cancelBuild,
  checkForUpdates,
  installAndBuildHelixSR,
  updateAllGames,
} from "../api";
import type {
  BuildOptions,
  CoreProgressState,
  CoreStatus,
  UpdateCheckResult,
} from "../types";

export interface CoreSetupViewProps {
  status: CoreStatus | null;
  loading: boolean;
  onRefreshStatus: () => Promise<void>;
  onGamesUpdated?: () => Promise<void>;
  buildOptions: BuildOptions;
  onChangeBuildOptions: (next: BuildOptions) => void;
  isBuilding: boolean;
  setIsBuilding: (building: boolean) => void;
  progress: CoreProgressState | null;
  setProgress: (progress: CoreProgressState | null) => void;
  notice: { text: string; isError?: boolean } | null;
  setNotice: (notice: { text: string; isError?: boolean } | null) => void;
}

function formatVersionLabel(ver?: string | null): string {
  if (!ver) {
    return "Not installed";
  }
  const trimmed = ver.trim();
  if (!trimmed) {
    return "Not installed";
  }
  return trimmed.startsWith("v") || trimmed.startsWith("V") ? trimmed : `v${trimmed}`;
}

function ReadyPill({ label, ready }: { label: string; ready: boolean }) {
  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: "4px",
        padding: "2px 8px",
        borderRadius: "10px",
        fontSize: "11px",
        fontWeight: 600,
        backgroundColor: ready ? "rgba(76, 175, 80, 0.2)" : "rgba(255, 255, 255, 0.08)",
        color: ready ? "#81c784" : "#9aa0a6",
        border: `1px solid ${ready ? "rgba(129, 199, 132, 0.45)" : "rgba(255, 255, 255, 0.14)"}`,
      }}
    >
      <span>{ready ? "●" : "○"}</span>
      <span>{label}</span>
    </span>
  );
}

/**
 * Core HelixSR & HelixSR-Scaler installation, update, and build view.
 */
export function CoreSetupView({
  status,
  loading,
  onRefreshStatus,
  onGamesUpdated,
  buildOptions,
  onChangeBuildOptions,
  isBuilding,
  setIsBuilding,
  progress,
  setProgress,
  notice,
  setNotice,
}: CoreSetupViewProps) {
  const [checkingUpdates, setCheckingUpdates] = useState(false);
  const [updateInfo, setUpdateInfo] = useState<UpdateCheckResult | null>(null);
  const [updatingGames, setUpdatingGames] = useState(false);

  const handleCheckUpdates = async () => {
    setCheckingUpdates(true);
    setNotice(null);
    try {
      const res = await checkForUpdates(true);
      setUpdateInfo(res);
      if (!res.ok) {
        setNotice({ text: res.error || "Failed to check for updates.", isError: true });
      } else if (res.update_available) {
        setNotice({ text: "Update available for HelixSR core." });
      } else {
        setNotice({ text: "HelixSR and HelixSR-Scaler are up to date." });
      }
      await onRefreshStatus();
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : "Update check failed.",
        isError: true,
      });
    } finally {
      setCheckingUpdates(false);
    }
  };

  const handleInstallOrUpdate = async () => {
    setIsBuilding(true);
    setNotice(null);
    setProgress({ stage: "Starting", percent: 0, message: "Preparing download and build..." });
    try {
      const res = await installAndBuildHelixSR(
        buildOptions.build_preset_k,
        buildOptions.no_fg,
        buildOptions.vulkan,
        buildOptions.rebuild
      );
      if (!res.ok) {
        setIsBuilding(false);
        setNotice({
          text: res.error || res.message || "Install / build failed.",
          isError: !res.cancelled,
        });
      } else if (res.message) {
        setNotice({ text: res.message });
      }
    } catch (err) {
      setIsBuilding(false);
      setNotice({
        text: err instanceof Error ? err.message : "Install / build failed.",
        isError: true,
      });
    }
  };

  const handleCancelBuild = async () => {
    try {
      const res = await cancelBuild();
      setNotice({
        text: res.ok ? res.message || "Build cancelled." : res.error || "Unable to cancel build.",
        isError: !res.ok,
      });
      if (res.ok) {
        setIsBuilding(false);
      }
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : "Failed to cancel build.",
        isError: true,
      });
    }
  };

  const handleUpdateAllGames = async () => {
    setUpdatingGames(true);
    setNotice(null);
    try {
      const res = await updateAllGames();
      if (!res.ok) {
        setNotice({ text: res.error || "Failed to update patched games.", isError: true });
      } else {
        const failed = res.failed_count ?? 0;
        const updated = res.updated_count ?? 0;
        setNotice({
          text:
            failed > 0
              ? `Updated ${updated} game(s), ${failed} failed.`
              : `Updated ${updated} patched game(s).`,
          isError: failed > 0,
        });
      }
      await onRefreshStatus();
      if (onGamesUpdated) {
        await onGamesUpdated();
      }
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : "Failed to update patched games.",
        isError: true,
      });
    } finally {
      setUpdatingGames(false);
    }
  };

  const updateAvailable = Boolean(updateInfo?.update_available ?? status?.update_available);
  const latestHelix = updateInfo?.latest_helixsr_version ?? status?.latest_helixsr_version;
  const latestScaler = updateInfo?.latest_scaler_version ?? status?.latest_scaler_version;
  const ready = status?.ready ?? {
    hlx_dlss: false,
    hlx_fsr4: false,
    framegen: false,
    preset_k: false,
  };
  const patchedCount = status?.patched_count ?? 0;
  const isInstalled = Boolean(status?.helixsr_version || status?.scaler_version);

  return (
    <>
      <PanelSection title="Core Status">
        <PanelSectionRow>
          <Field
            label="HelixSR"
            description={formatVersionLabel(status?.helixsr_version)}
            bottomSeparator="none"
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <Field
            label="HelixSR-Scaler"
            description={formatVersionLabel(status?.scaler_version)}
            bottomSeparator="standard"
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <div
            style={{
              display: "flex",
              flexWrap: "wrap",
              gap: "6px",
              padding: "6px 0",
            }}
          >
            <ReadyPill label="HLX DLSS" ready={ready.hlx_dlss} />
            <ReadyPill label="HLX FSR 4" ready={ready.hlx_fsr4} />
            {(ready.framegen || !buildOptions.no_fg) && (
              <ReadyPill label="FrameGen" ready={ready.framegen} />
            )}
            <ReadyPill label="Preset K" ready={ready.preset_k} />
          </div>
        </PanelSectionRow>

        {updateAvailable && (
          <PanelSectionRow>
            <div
              style={{
                width: "100%",
                maxWidth: "100%",
                boxSizing: "border-box",
                padding: "8px 10px",
                borderRadius: "6px",
                backgroundColor: "rgba(26, 159, 255, 0.16)",
                border: "1px solid rgba(26, 159, 255, 0.45)",
                color: "#9fd4ff",
                fontSize: "12px",
                lineHeight: 1.4,
                overflowWrap: "anywhere",
                wordBreak: "break-word",
              }}
            >
              <strong>Update Available</strong>
              {(latestHelix || latestScaler) && (
                <div>
                  {latestHelix ? `HelixSR: ${formatVersionLabel(latestHelix)}` : ""}
                  {latestHelix && latestScaler ? " · " : ""}
                  {latestScaler ? `Scaler: ${formatVersionLabel(latestScaler)}` : ""}
                </div>
              )}
            </div>
          </PanelSectionRow>
        )}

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

      <PanelSection title="Build Options">
        <PanelSectionRow>
          <ToggleField
            label="Build Preset K"
            description="Sharper HLX DLSS preset"
            checked={buildOptions.build_preset_k}
            disabled={isBuilding}
            onChange={(val) => onChangeBuildOptions({ ...buildOptions, build_preset_k: val })}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <ToggleField
            label="Build Frame Generation"
            description="Optional (~400 MB extra); off by default"
            checked={!buildOptions.no_fg}
            disabled={isBuilding}
            onChange={(val) => onChangeBuildOptions({ ...buildOptions, no_fg: !val })}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <ToggleField
            label="Force Clean Rebuild"
            description="Recompile binaries from source"
            checked={buildOptions.rebuild}
            disabled={isBuilding}
            onChange={(val) => onChangeBuildOptions({ ...buildOptions, rebuild: val })}
          />
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Actions">
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={checkingUpdates || isBuilding || loading}
            onClick={handleCheckUpdates}
          >
            {checkingUpdates ? "Checking for Updates..." : "Check for Updates"}
          </ButtonItem>
        </PanelSectionRow>

        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={isBuilding || loading}
            onClick={handleInstallOrUpdate}
          >
            {isBuilding
              ? "Installing / Building..."
              : isInstalled
              ? "Install / Update HelixSR"
              : "Install HelixSR"}
          </ButtonItem>
        </PanelSectionRow>

        {(isBuilding || progress) && (
          <PanelSectionRow>
            <div style={{ width: "100%", padding: "4px 0" }}>
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  fontSize: "12px",
                  marginBottom: "4px",
                  color: "#dcdedf",
                }}
              >
                <span>{progress?.stage || "Building"}</span>
                <span>{Math.round(progress?.percent ?? 0)}%</span>
              </div>
              <ProgressBar
                nProgress={progress?.percent ?? 0}
                indeterminate={isBuilding && (progress?.percent ?? 0) === 0}
              />
              {progress?.message && (
                <div
                  style={{
                    fontSize: "11px",
                    color: "#9aa0a6",
                    marginTop: "4px",
                    overflowWrap: "anywhere",
                    wordBreak: "break-word",
                  }}
                >
                  {progress.message}
                </div>
              )}
            </div>
          </PanelSectionRow>
        )}

        {isBuilding && (
          <PanelSectionRow>
            <ButtonItem layout="below" onClick={handleCancelBuild}>
              Cancel Build
            </ButtonItem>
          </PanelSectionRow>
        )}

        {patchedCount > 0 && (
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              disabled={updatingGames || isBuilding}
              onClick={handleUpdateAllGames}
            >
              {updatingGames
                ? "Updating Patched Games..."
                : `Update All Patched Games (${patchedCount})`}
            </ButtonItem>
          </PanelSectionRow>
        )}
      </PanelSection>
    </>
  );
}
