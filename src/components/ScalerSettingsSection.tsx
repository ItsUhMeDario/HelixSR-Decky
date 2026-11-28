import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuickAccessVisible } from "@decky/api";
import {
  ButtonItem,
  DropdownItem,
  PanelSection,
  PanelSectionRow,
  SliderField,
  ToggleField,
  type SingleDropdownOption,
} from "@decky/ui";
import {
  applyPreset,
  getGameSettings,
  toggleInGameOverlay,
  updateGameSettings,
} from "../api";
import type { LiveState, PresetId, SteamGameInfo } from "../types";

export interface ScalerSettingsSectionProps {
  game: SteamGameInfo;
  isRunning: boolean;
}

const UPSCALER_OPTIONS: SingleDropdownOption[] = [
  { data: "auto", label: "Auto" },
  { data: "dlss", label: "HLX DLSS (dlss)" },
  { data: "ffx", label: "HLX FSR 4 (ffx)" },
  { data: "xess", label: "XeSS (xess)" },
  { data: "fsr22", label: "FSR 2.2 (fsr22)" },
  { data: "fsr21", label: "FSR 2.1 (fsr21)" },
];

const FFX_INDEX_OPTIONS: SingleDropdownOption[] = [
  { data: "0", label: "0 - HLX FSR 4" },
  { data: "1", label: "1 - HLX FSR 4 Full" },
  { data: "2", label: "2 - AMD FSR 3.1" },
];

const FG_INTERP_OPTIONS: SingleDropdownOption[] = [
  { data: "auto", label: "Auto" },
  { data: "2", label: "2x" },
  { data: "3", label: "3x" },
  { data: "4", label: "4x" },
  { data: "5", label: "5x" },
  { data: "6", label: "6x" },
];

const INT8_OPTIONS: SingleDropdownOption[] = [
  { data: "auto", label: "Auto" },
  { data: "on", label: "On" },
  { data: "off", label: "Off" },
];

const DEEP_REUSE_OPTIONS: SingleDropdownOption[] = [
  { data: "auto", label: "Auto" },
  { data: "exact", label: "Exact" },
  { data: "1:2", label: "1:2" },
  { data: "1:4", label: "1:4" },
];

const WAVE_SIZE_OPTIONS: SingleDropdownOption[] = [
  { data: "auto", label: "Auto" },
  { data: "64", label: "64" },
  { data: "32", label: "32" },
];

const QUICK_FLOW_OPTIONS: SingleDropdownOption[] = [
  { data: "auto", label: "Auto" },
  { data: "off", label: "Off" },
  { data: "fast", label: "Fast" },
  { data: "fastest", label: "Fastest" },
];

const FG_INPUT_OPTIONS: SingleDropdownOption[] = [
  { data: "auto", label: "Auto" },
  { data: "nvngxfg", label: "nvngxfg" },
];

const FG_NVNGX_REPLACEMENT_OPTIONS: SingleDropdownOption[] = [
  { data: "HelixSR-FG", label: "HelixSR-FG" },
  { data: "auto", label: "Auto" },
];

const ON_OFF_OPTIONS: SingleDropdownOption[] = [
  { data: "on", label: "On" },
  { data: "off", label: "Off" },
];

const SPOOF_OPTIONS: SingleDropdownOption[] = [
  { data: "auto", label: "Auto" },
  { data: "true", label: "True" },
  { data: "false", label: "False" },
];

const NETWORK_RESOLUTION_OPTIONS: SingleDropdownOption[] = [
  { data: "full", label: "Full" },
  { data: "fast", label: "Fast" },
];

const SHARPENER_OPTIONS: SingleDropdownOption[] = [
  { data: "off", label: "Off" },
  { data: "rcas", label: "AMD RCAS" },
  { data: "nvidia", label: "NVIDIA" },
];

function parseBoolSetting(raw: string | undefined, fallback: boolean): boolean {
  if (raw === undefined) {
    return fallback;
  }
  const normalized = raw.trim().toLowerCase();
  if (normalized === "true" || normalized === "1" || normalized === "on" || normalized === "yes") {
    return true;
  }
  if (normalized === "false" || normalized === "0" || normalized === "off" || normalized === "no") {
    return false;
  }
  return fallback;
}

function formatBoolSetting(value: boolean, currentRaw: string | undefined): string {
  const normalized = (currentRaw ?? "").trim().toLowerCase();
  if (normalized === "on" || normalized === "off") {
    return value ? "on" : "off";
  }
  return value ? "true" : "false";
}

function parseNumberSetting(
  raw: string | undefined,
  fallback: number,
  min: number,
  max: number
): number {
  if (raw === undefined) {
    return fallback;
  }
  const parsed = Number.parseFloat(raw);
  if (!Number.isFinite(parsed)) {
    return fallback;
  }
  return Math.max(min, Math.min(max, parsed));
}

function resolveActiveUpscalerKey(api: string | null | undefined): string | null {
  if (!api) {
    return null;
  }
  const lower = api.trim().toLowerCase();
  if (lower.includes("11")) {
    return "Dx11Upscaler";
  }
  if (lower.includes("vulkan") || lower === "vk") {
    return "VulkanUpscaler";
  }
  if (lower.includes("12")) {
    return "Dx12Upscaler";
  }
  return null;
}

function normalizeChoice(
  raw: string | undefined,
  options: SingleDropdownOption[],
  fallback: string
): string {
  if (!raw) {
    return fallback;
  }
  const trimmed = raw.trim();
  const exact = options.find((o) => String(o.data) === trimmed);
  if (exact) {
    return String(exact.data);
  }
  const ci = options.find((o) => String(o.data).toLowerCase() === trimmed.toLowerCase());
  return ci ? String(ci.data) : fallback;
}

/**
 * Live ASI + INI settings panel for HelixSR-Scaler and compact helixsr.ini controls for FSR 3.1 drop-in.
 */
export function ScalerSettingsSection({ game, isRunning }: ScalerSettingsSectionProps) {
  const qamVisible = typeof useQuickAccessVisible === "function" ? useQuickAccessVisible() : true;
  const way = game.installed_way === "fsr" ? "fsr" : "scaler";
  const [settings, setSettings] = useState<Record<string, string>>({});
  const [liveState, setLiveState] = useState<LiveState>({ connected: false });
  const [loading, setLoading] = useState(true);
  const [busyPreset, setBusyPreset] = useState<PresetId | null>(null);
  const [togglingOverlay, setTogglingOverlay] = useState(false);
  const [notice, setNotice] = useState<{ text: string; isError?: boolean } | null>(null);

  const inFlightRef = useRef(false);
  const lastLocalEditRef = useRef(0);
  const sliderTimersRef = useRef<Record<string, number>>({});

  const clearSliderTimers = useCallback(() => {
    Object.values(sliderTimersRef.current).forEach((timerId) => window.clearTimeout(timerId));
    sliderTimersRef.current = {};
  }, []);

  const fetchSettings = useCallback(
    async (silent = false) => {
      if (inFlightRef.current) {
        return;
      }
      inFlightRef.current = true;
      if (!silent) {
        setLoading(true);
      }
      const requestStart = Date.now();
      try {
        const res = await getGameSettings(game.exe_dir, way);
        if (!res.ok) {
          if (!silent) {
            setNotice({ text: res.error || "Failed to read game settings.", isError: true });
          }
          return;
        }
        setLiveState(res.live_state ?? { connected: false });
        // Avoid overwriting freshly dragged slider state if a local edit occurred after fetch started.
        if (lastLocalEditRef.current <= requestStart) {
          setSettings(res.settings ?? {});
        }
      } catch (err) {
        if (!silent) {
          setNotice({
            text: err instanceof Error ? err.message : "Failed to load settings.",
            isError: true,
          });
        }
      } finally {
        inFlightRef.current = false;
        if (!silent) {
          setLoading(false);
        }
      }
    },
    [game.exe_dir, way]
  );

  useEffect(() => {
    clearSliderTimers();
    setNotice(null);
    void fetchSettings(false);
    return () => clearSliderTimers();
  }, [clearSliderTimers, fetchSettings]);

  useEffect(() => {
    if (!qamVisible || way !== "scaler" || !isRunning) {
      return;
    }
    void fetchSettings(true);
    const intervalId = window.setInterval(() => {
      void fetchSettings(true);
    }, 2000);
    return () => window.clearInterval(intervalId);
  }, [fetchSettings, isRunning, qamVisible, way]);

  const commitUpdates = useCallback(
    async (updates: Record<string, string>) => {
      lastLocalEditRef.current = Date.now();
      setSettings((prev) => ({ ...prev, ...updates }));
      setNotice(null);
      try {
        const res = await updateGameSettings(game.exe_dir, updates, way);
        if (!res.ok) {
          setNotice({ text: res.error || "Failed to update setting.", isError: true });
          return;
        }
        if (res.settings) {
          setSettings(res.settings);
        }
        if (res.live_state) {
          setLiveState(res.live_state);
        }
      } catch (err) {
        setNotice({
          text: err instanceof Error ? err.message : "Failed to save settings.",
          isError: true,
        });
      }
    },
    [game.exe_dir, way]
  );

  const scheduleSliderUpdate = useCallback(
    (key: string, formattedValue: string) => {
      lastLocalEditRef.current = Date.now();
      setSettings((prev) => ({ ...prev, [key]: formattedValue }));

      const existing = sliderTimersRef.current[key];
      if (existing !== undefined) {
        window.clearTimeout(existing);
      }
      sliderTimersRef.current[key] = window.setTimeout(() => {
        delete sliderTimersRef.current[key];
        void commitUpdates({ [key]: formattedValue });
      }, 150);
    },
    [commitUpdates]
  );

  const handleApplyPreset = async (presetId: PresetId) => {
    setBusyPreset(presetId);
    setNotice(null);
    try {
      const res = await applyPreset(game.exe_dir, presetId);
      if (!res.ok) {
        setNotice({ text: res.error || "Failed to apply preset.", isError: true });
        return;
      }
      if (res.settings) {
        setSettings(res.settings);
      }
      if (res.live_state) {
        setLiveState(res.live_state);
      }
      const labels: Record<PresetId, string> = {
        deck_balanced: "Deck Balanced",
        deck_quality: "Deck Quality",
        smooth_fg: "Smooth FG",
      };
      setNotice({ text: `Applied ${labels[presetId]} preset.` });
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : "Failed to apply preset.",
        isError: true,
      });
    } finally {
      setBusyPreset(null);
    }
  };

  const handleToggleOverlay = async () => {
    setTogglingOverlay(true);
    setNotice(null);
    try {
      const res = await toggleInGameOverlay(game.exe_dir);
      if (!res.ok) {
        setNotice({ text: res.error || "Failed to toggle overlay.", isError: true });
      } else {
        setNotice({
          text: res.live_sent
            ? "Sent Insert toggle to in-game overlay."
            : "Game not connected via ASI; press Insert in-game.",
        });
      }
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : "Overlay toggle failed.",
        isError: true,
      });
    } finally {
      setTogglingOverlay(false);
    }
  };

  const activeUpscalerKey = useMemo(
    () => resolveActiveUpscalerKey(liveState.api),
    [liveState.api]
  );

  const selectedUpscaler = useMemo(() => {
    const key = activeUpscalerKey ?? "Dx12Upscaler";
    return normalizeChoice(settings[key], UPSCALER_OPTIONS, "auto");
  }, [activeUpscalerKey, settings]);

  const handleUpscalerChange = (opt: SingleDropdownOption) => {
    const val = String(opt.data);
    if (activeUpscalerKey) {
      void commitUpdates({ [activeUpscalerKey]: val });
    } else {
      // When no running graphics API is reported, apply consistently across DX12/DX11/Vulkan.
      void commitUpdates({
        Dx12Upscaler: val,
        Dx11Upscaler: val,
        VulkanUpscaler: val,
      });
    }
  };

  const fgEnabled = parseBoolSetting(settings.FGEnabled, false);
  const forceDmfg = parseBoolSetting(settings.FGDLSSGOverrideForceDMFG, false);
  const dmfgTargetFps = Math.round(
    parseNumberSetting(settings.FGDLSSGFramerateTargetDMFG, 60, 30, 120)
  );
  const overrideSharpness = parseBoolSetting(settings.OverrideSharpness, false);
  const sharpnessValue = parseNumberSetting(settings.Sharpness, 0.3, 0, 1);
  const pauseFgInMenu = parseBoolSetting(settings.PauseFGInMenu, true);

  const ffxUpscalerIndex = normalizeChoice(settings.FfxUpscalerIndex, FFX_INDEX_OPTIONS, "0");
  const fgInterpCount = normalizeChoice(
    settings.FGDLSSGOverrideInterpolationCount,
    FG_INTERP_OPTIONS,
    "auto"
  );

  const int8Val = normalizeChoice(settings.Int8, INT8_OPTIONS, "auto");
  const deepReuseVal = normalizeChoice(settings.DeepReuse, DEEP_REUSE_OPTIONS, "auto");
  const waveSizeVal = normalizeChoice(settings.WaveSize, WAVE_SIZE_OPTIONS, "auto");
  const quickFlowVal = normalizeChoice(settings.QuickFlow, QUICK_FLOW_OPTIONS, "auto");
  const fgInputVal = normalizeChoice(settings.FGInput, FG_INPUT_OPTIONS, "auto");
  const fgNvngxVal = normalizeChoice(
    settings.FGNvngxReplacement,
    FG_NVNGX_REPLACEMENT_OPTIONS,
    "HelixSR-FG"
  );
  const latencyPacingVal = normalizeChoice(settings.LatencyPacing, ON_OFF_OPTIONS, "on");
  const sceneChangeVal = normalizeChoice(settings.SceneChange, ON_OFF_OPTIONS, "on");
  const spoofingDxgiVal = normalizeChoice(settings.SpoofingDxgi, SPOOF_OPTIONS, "auto");
  const spoofingVulkanVal = normalizeChoice(settings.SpoofingVulkan, SPOOF_OPTIONS, "auto");
  const networkResVal = normalizeChoice(
    settings.NetworkResolution,
    NETWORK_RESOLUTION_OPTIONS,
    "full"
  );
  const sharpenerVal = normalizeChoice(settings.Sharpener, SHARPENER_OPTIONS, "off");

  if (way === "fsr") {
    return (
      <PanelSection title="HelixSR FSR 3.1 Drop-in Settings">
        <PanelSectionRow>
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              padding: "4px 0 8px",
            }}
          >
            <span
              style={{
                padding: "3px 8px",
                borderRadius: "10px",
                fontSize: "11px",
                fontWeight: 600,
                backgroundColor: "rgba(255, 255, 255, 0.08)",
                border: "1px solid rgba(255, 255, 255, 0.16)",
                color: "#cfd4d8",
              }}
            >
              Saved to helixsr.ini (Applies on Launch)
            </span>
          </div>
        </PanelSectionRow>

        <PanelSectionRow>
          <DropdownItem
            label="Int8 Acceleration"
            rgOptions={INT8_OPTIONS}
            selectedOption={int8Val}
            disabled={loading}
            onChange={(opt) => void commitUpdates({ Int8: String(opt.data) })}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <DropdownItem
            label="Network Resolution"
            rgOptions={NETWORK_RESOLUTION_OPTIONS}
            selectedOption={networkResVal}
            disabled={loading}
            onChange={(opt) => void commitUpdates({ NetworkResolution: String(opt.data) })}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <DropdownItem
            label="DeepReuse"
            rgOptions={DEEP_REUSE_OPTIONS.filter((o) => String(o.data) !== "auto")}
            selectedOption={deepReuseVal === "auto" ? "exact" : deepReuseVal}
            disabled={loading}
            onChange={(opt) => void commitUpdates({ DeepReuse: String(opt.data) })}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <DropdownItem
            label="Sharpener"
            rgOptions={SHARPENER_OPTIONS}
            selectedOption={sharpenerVal}
            disabled={loading}
            onChange={(opt) => void commitUpdates({ Sharpener: String(opt.data) })}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <SliderField
            label="Sharpness"
            value={sharpnessValue}
            min={0}
            max={1}
            step={0.05}
            showValue={true}
            disabled={loading || sharpenerVal === "off"}
            onChange={(val) => scheduleSliderUpdate("Sharpness", val.toFixed(2))}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <DropdownItem
            label="WaveSize"
            rgOptions={WAVE_SIZE_OPTIONS}
            selectedOption={waveSizeVal}
            disabled={loading}
            onChange={(opt) => void commitUpdates({ WaveSize: String(opt.data) })}
          />
        </PanelSectionRow>

        {notice && (
          <PanelSectionRow>
            <div
              style={{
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
              }}
            >
              {notice.text}
            </div>
          </PanelSectionRow>
        )}
      </PanelSection>
    );
  }

  const connected = Boolean(liveState.connected);
  const liveReady = connected && liveState.live_supported !== false;

  return (
    <>
      <PanelSection title="HelixSR-Scaler Status & Presets">
        <PanelSectionRow>
          <div
            style={{
              display: "flex",
              flexDirection: "column",
              gap: "6px",
              padding: "4px 0 8px",
              width: "100%",
            }}
          >
            <span
              style={{
                display: "inline-flex",
                alignSelf: "flex-start",
                alignItems: "center",
                gap: "6px",
                padding: "3px 9px",
                borderRadius: "10px",
                fontSize: "11px",
                fontWeight: 600,
                backgroundColor: liveReady
                  ? "rgba(76, 175, 80, 0.22)"
                  : connected
                    ? "rgba(255, 183, 77, 0.18)"
                    : "rgba(255, 255, 255, 0.08)",
                border: `1px solid ${
                  liveReady
                    ? "rgba(129, 199, 132, 0.5)"
                    : connected
                      ? "rgba(255, 183, 77, 0.45)"
                      : "rgba(255, 255, 255, 0.16)"
                }`,
                color: liveReady ? "#81c784" : connected ? "#ffb74d" : "#cfd4d8",
              }}
            >
              <span>{connected ? "●" : "○"}</span>
              <span>
                {liveReady
                  ? "Live In-Game (ASI Connected)"
                  : connected
                    ? "ASI Attached (INI-Only Fallback)"
                    : "Saved to INI (Applies on Launch)"}
              </span>
            </span>

            {(liveState.api || liveState.backend) && (
              <div style={{ fontSize: "12px", color: "#9aa0a6" }}>
                {liveState.api ? `API: ${liveState.api}` : ""}
                {liveState.api && liveState.backend ? " · " : ""}
                {liveState.backend ? `Backend: ${liveState.backend}` : ""}
              </div>
            )}
          </div>
        </PanelSectionRow>

        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={loading || busyPreset !== null}
            onClick={() => void handleApplyPreset("deck_balanced")}
          >
            {busyPreset === "deck_balanced" ? "Applying..." : "Preset: Deck Balanced"}
          </ButtonItem>
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={loading || busyPreset !== null}
            onClick={() => void handleApplyPreset("deck_quality")}
          >
            {busyPreset === "deck_quality" ? "Applying..." : "Preset: Deck Quality"}
          </ButtonItem>
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={loading || busyPreset !== null}
            onClick={() => void handleApplyPreset("smooth_fg")}
          >
            {busyPreset === "smooth_fg" ? "Applying..." : "Preset: Smooth FG"}
          </ButtonItem>
        </PanelSectionRow>

        {notice && (
          <PanelSectionRow>
            <div
              style={{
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
              }}
            >
              {notice.text}
            </div>
          </PanelSectionRow>
        )}
      </PanelSection>

      <PanelSection title="Live Controls">
        <PanelSectionRow>
          <div style={{ fontSize: "11px", color: "#81c784", paddingBottom: "4px" }}>
            Apply Immediately In-Game
          </div>
        </PanelSectionRow>

        <PanelSectionRow>
          <DropdownItem
            label={activeUpscalerKey ? `Upscaler (${liveState.api})` : "Upscaler"}
            rgOptions={UPSCALER_OPTIONS}
            selectedOption={selectedUpscaler}
            disabled={loading}
            onChange={handleUpscalerChange}
          />
        </PanelSectionRow>

        {selectedUpscaler === "ffx" && (
          <PanelSectionRow>
            <DropdownItem
              label="FFX Upscaler Index"
              rgOptions={FFX_INDEX_OPTIONS}
              selectedOption={ffxUpscalerIndex}
              disabled={loading}
              onChange={(opt) => void commitUpdates({ FfxUpscalerIndex: String(opt.data) })}
            />
          </PanelSectionRow>
        )}

        <PanelSectionRow>
          <ToggleField
            label="Frame Generation (FGEnabled)"
            checked={fgEnabled}
            disabled={loading}
            onChange={(checked) =>
              void commitUpdates({ FGEnabled: formatBoolSetting(checked, settings.FGEnabled) })
            }
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <DropdownItem
            label="FG Interpolation Count"
            rgOptions={FG_INTERP_OPTIONS}
            selectedOption={fgInterpCount}
            disabled={loading}
            onChange={(opt) =>
              void commitUpdates({ FGDLSSGOverrideInterpolationCount: String(opt.data) })
            }
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <ToggleField
            label="Force Dynamic Multi-FG"
            checked={forceDmfg}
            disabled={loading}
            onChange={(checked) =>
              void commitUpdates({
                FGDLSSGOverrideForceDMFG: formatBoolSetting(
                  checked,
                  settings.FGDLSSGOverrideForceDMFG
                ),
              })
            }
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <SliderField
            label="DMFG Target FPS"
            value={dmfgTargetFps}
            min={30}
            max={120}
            step={1}
            showValue={true}
            valueSuffix=" FPS"
            disabled={loading}
            onChange={(val) =>
              scheduleSliderUpdate("FGDLSSGFramerateTargetDMFG", String(Math.round(val)))
            }
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <ToggleField
            label="Override Sharpness"
            checked={overrideSharpness}
            disabled={loading}
            onChange={(checked) =>
              void commitUpdates({
                OverrideSharpness: formatBoolSetting(checked, settings.OverrideSharpness),
              })
            }
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <SliderField
            label="Sharpness"
            value={sharpnessValue}
            min={0}
            max={1}
            step={0.05}
            showValue={true}
            disabled={loading || !overrideSharpness}
            onChange={(val) => scheduleSliderUpdate("Sharpness", val.toFixed(2))}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <ToggleField
            label="Pause FG In Menu"
            checked={pauseFgInMenu}
            disabled={loading}
            onChange={(checked) =>
              void commitUpdates({
                PauseFGInMenu: formatBoolSetting(checked, settings.PauseFGInMenu),
              })
            }
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <ButtonItem layout="below" disabled={togglingOverlay} onClick={handleToggleOverlay}>
            {togglingOverlay ? "Toggling Overlay..." : "Toggle In-Game Scaler Menu (Insert)"}
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Engine & Spoofing">
        <PanelSectionRow>
          <div style={{ paddingBottom: "4px" }}>
            <span
              style={{
                display: "inline-block",
                padding: "2px 8px",
                borderRadius: "10px",
                fontSize: "11px",
                fontWeight: 600,
                backgroundColor: "rgba(255, 167, 38, 0.16)",
                border: "1px solid rgba(255, 167, 38, 0.45)",
                color: "#ffcc80",
              }}
            >
              Restart game to apply
            </span>
          </div>
        </PanelSectionRow>

        <PanelSectionRow>
          <DropdownItem
            label="Int8"
            rgOptions={INT8_OPTIONS}
            selectedOption={int8Val}
            disabled={loading}
            onChange={(opt) => void commitUpdates({ Int8: String(opt.data) })}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <DropdownItem
            label="DeepReuse"
            rgOptions={DEEP_REUSE_OPTIONS}
            selectedOption={deepReuseVal}
            disabled={loading}
            onChange={(opt) => void commitUpdates({ DeepReuse: String(opt.data) })}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <DropdownItem
            label="WaveSize"
            rgOptions={WAVE_SIZE_OPTIONS}
            selectedOption={waveSizeVal}
            disabled={loading}
            onChange={(opt) => void commitUpdates({ WaveSize: String(opt.data) })}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <DropdownItem
            label="QuickFlow"
            rgOptions={QUICK_FLOW_OPTIONS}
            selectedOption={quickFlowVal}
            disabled={loading}
            onChange={(opt) => void commitUpdates({ QuickFlow: String(opt.data) })}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <DropdownItem
            label="FG Input"
            rgOptions={FG_INPUT_OPTIONS}
            selectedOption={fgInputVal}
            disabled={loading}
            onChange={(opt) => void commitUpdates({ FGInput: String(opt.data) })}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <DropdownItem
            label="FG NVNGX Replacement"
            rgOptions={FG_NVNGX_REPLACEMENT_OPTIONS}
            selectedOption={fgNvngxVal}
            disabled={loading}
            onChange={(opt) => void commitUpdates({ FGNvngxReplacement: String(opt.data) })}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <DropdownItem
            label="Latency Pacing"
            rgOptions={ON_OFF_OPTIONS}
            selectedOption={latencyPacingVal}
            disabled={loading}
            onChange={(opt) => void commitUpdates({ LatencyPacing: String(opt.data) })}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <DropdownItem
            label="Scene Change"
            rgOptions={ON_OFF_OPTIONS}
            selectedOption={sceneChangeVal}
            disabled={loading}
            onChange={(opt) => void commitUpdates({ SceneChange: String(opt.data) })}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <DropdownItem
            label="Spoofing DXGI"
            rgOptions={SPOOF_OPTIONS}
            selectedOption={spoofingDxgiVal}
            disabled={loading}
            onChange={(opt) => void commitUpdates({ SpoofingDxgi: String(opt.data) })}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <DropdownItem
            label="Spoofing Vulkan"
            rgOptions={SPOOF_OPTIONS}
            selectedOption={spoofingVulkanVal}
            disabled={loading}
            onChange={(opt) => void commitUpdates({ SpoofingVulkan: String(opt.data) })}
          />
        </PanelSectionRow>
      </PanelSection>
    </>
  );
}
