import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuickAccessVisible } from "@decky/api";
import {
  ButtonItem,
  PanelSection,
  PanelSectionRow,
  SliderField,
  ToggleField,
  type SingleDropdownOption,
} from "@decky/ui";
import { GuardedDropdownItem } from "./GuardedDropdownItem";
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

type UpscalerModelId =
  | "auto"
  | "hlx_fsr4"
  | "hlx_fsr4_full"
  | "hlx_dlss"
  | "hlx_dlss_k"
  | "amd_fsr"
  | "xess"
  | "fsr22";

const MODEL_DRAFT_KEYS = [
  "Dx12Upscaler",
  "Dx11Upscaler",
  "VulkanUpscaler",
  "FfxUpscalerIndex",
  "HelixSRDlss",
  "DlssModel",
] as const;

const SHARPENER_OPTIONS: SingleDropdownOption[] = [
  { data: "off", label: "Off" },
  { data: "rcas", label: "AMD RCAS" },
  { data: "nvidia", label: "NVIDIA" },
];

const FRIENDLY_MODEL_NAMES: Record<string, string> = {
  auto: "Auto",
  hlx_fsr4: "HLX FSR 4",
  "HLX FSR 4 Full": "HLX FSR 4 Full",
  hlx_fsr4_full: "HLX FSR 4 Full",
  hlx_dlss: "HLX DLSS",
  hlx_dlss_k: "HLX DLSS (Preset K)",
  amd_fsr: "AMD FSR 3.1",
  ffx: "HLX FSR 4",
  ffx_12: "HLX FSR 4",
  dlss: "HLX DLSS",
  dlss_12: "HLX DLSS",
  xess: "Intel XeSS",
  xess_12: "Intel XeSS",
  fsr22: "AMD FSR 2.2",
  fsr22_12: "AMD FSR 2.2",
  fsr21: "AMD FSR 2.1",
  fsr21_12: "AMD FSR 2.1",
};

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

function formatFriendlyModel(raw: string | null | undefined): string {
  if (!raw) {
    return "";
  }
  const trimmed = raw.trim();
  if (!trimmed || trimmed === "unknown") {
    return "";
  }
  return FRIENDLY_MODEL_NAMES[trimmed] ?? trimmed;
}

const NOTICE_BOX_BASE_STYLE = {
  width: "100%",
  maxWidth: "100%",
  boxSizing: "border-box" as const,
  padding: "8px 10px",
  borderRadius: "6px",
  fontSize: "12px",
  lineHeight: 1.35,
  overflowWrap: "anywhere" as const,
  wordBreak: "break-word" as const,
};

/**
 * Live ASI + INI settings panel for HelixSR-Scaler and compact helixsr.ini controls for FSR 3.1 drop-in.
 */
export function ScalerSettingsSection({ game, isRunning }: ScalerSettingsSectionProps) {
  const qamVisible = typeof useQuickAccessVisible === "function" ? useQuickAccessVisible() : true;
  const way = game.installed_way === "fsr" ? "fsr" : "scaler";

  const [savedSettings, setSavedSettings] = useState<Record<string, string>>({});
  const [draftSettings, setDraftSettings] = useState<Record<string, string>>({});
  const [liveState, setLiveState] = useState<LiveState>({ connected: false });
  const [loading, setLoading] = useState(true);
  const [busyPreset, setBusyPreset] = useState<PresetId | null>(null);
  const [togglingOverlay, setTogglingOverlay] = useState(false);
  const [notice, setNotice] = useState<{ text: string; isError?: boolean } | null>(null);
  const [hasHelixsrIni, setHasHelixsrIni] = useState(false);
  const [fsrUpscaler, setFsrUpscaler] = useState<string | null>(null);
  const [presetKAvailable, setPresetKAvailable] = useState(false);
  const [dropdownSyncEpoch, setDropdownSyncEpoch] = useState(0);

  const inFlightRef = useRef(false);
  const sliderTimersRef = useRef<Record<string, number>>({});
  const dropdownOpenRef = useRef(false);
  const dropdownTimerRef = useRef<number | null>(null);

  const resetDropdownLock = useCallback(() => {
    if (dropdownTimerRef.current !== null) {
      window.clearTimeout(dropdownTimerRef.current);
      dropdownTimerRef.current = null;
    }
    dropdownOpenRef.current = false;
  }, []);

  const markDropdownClosed = useCallback(() => {
    if (dropdownTimerRef.current !== null) {
      window.clearTimeout(dropdownTimerRef.current);
    }
    dropdownTimerRef.current = window.setTimeout(() => {
      dropdownTimerRef.current = null;
      dropdownOpenRef.current = false;
    }, 500);
  }, []);

  const markDropdownOpen = useCallback(() => {
    if (dropdownTimerRef.current !== null) {
      window.clearTimeout(dropdownTimerRef.current);
    }
    dropdownOpenRef.current = true;
    dropdownTimerRef.current = window.setTimeout(() => {
      dropdownTimerRef.current = null;
      dropdownOpenRef.current = false;
    }, 15_000);
  }, []);

  const clearSliderTimers = useCallback(() => {
    Object.values(sliderTimersRef.current).forEach((timerId) => window.clearTimeout(timerId));
    sliderTimersRef.current = {};
    resetDropdownLock();
  }, [resetDropdownLock]);

  const fetchSettings = useCallback(
    async (silent = false) => {
      if (inFlightRef.current) {
        return;
      }
      inFlightRef.current = true;
      if (!silent) {
        setLoading(true);
      }
      try {
        const res = await getGameSettings(game.exe_dir, way);
        if (!res.ok) {
          if (!silent) {
            setNotice({ text: res.error || "Failed to read game settings.", isError: true });
          }
          return;
        }
        setLiveState(res.live_state ?? { connected: false });
        if (res.has_helixsr_ini !== undefined) {
          setHasHelixsrIni(Boolean(res.has_helixsr_ini));
        }
        if (res.fsr_upscaler !== undefined) {
          setFsrUpscaler(res.fsr_upscaler ?? null);
        }
        if (res.preset_k_available !== undefined) {
          setPresetKAvailable(Boolean(res.preset_k_available));
        }
        if (res.settings) {
          setSavedSettings(res.settings);
          setDropdownSyncEpoch((n) => n + 1);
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
    setDraftSettings({});
    void fetchSettings(false);
    return () => clearSliderTimers();
  }, [clearSliderTimers, fetchSettings]);

  useEffect(() => {
    if (!qamVisible || way !== "scaler" || !isRunning) {
      return;
    }
    const intervalId = window.setInterval(async () => {
      if (dropdownOpenRef.current) {
        return;
      }
      try {
        const res = await getGameSettings(game.exe_dir, way);
        if (res.ok) {
          if (res.live_state) {
            setLiveState((prev) => {
              if (
                prev.connected !== res.live_state.connected ||
                prev.live_supported !== res.live_state.live_supported ||
                prev.upscaler_active !== res.live_state.upscaler_active ||
                prev.api !== res.live_state.api ||
                prev.backend !== res.live_state.backend ||
                prev.active_model !== res.live_state.active_model ||
                prev.fg_active !== res.live_state.fg_active ||
                prev.overlay_visible !== res.live_state.overlay_visible
              ) {
                return res.live_state;
              }
              return prev;
            });
          }
          if (res.has_helixsr_ini !== undefined) {
            setHasHelixsrIni(Boolean(res.has_helixsr_ini));
          }
          if (res.fsr_upscaler !== undefined) {
            setFsrUpscaler(res.fsr_upscaler ?? null);
          }
          if (res.preset_k_available !== undefined) {
            setPresetKAvailable(Boolean(res.preset_k_available));
          }
        }
      } catch {}
    }, 2000);
    return () => window.clearInterval(intervalId);
  }, [game.exe_dir, isRunning, qamVisible, way]);

  const currentSettings = useMemo(
    () => ({ ...savedSettings, ...draftSettings }),
    [savedSettings, draftSettings]
  );

  const pendingKeys = useMemo(
    () => Object.keys(draftSettings).filter((k) => draftSettings[k] !== savedSettings[k]),
    [draftSettings, savedSettings]
  );
  const pendingCount = pendingKeys.length;

  const stageUpdates = useCallback((patch: Record<string, string>) => {
    setDraftSettings((prev) => ({ ...prev, ...patch }));
    setNotice(null);
  }, []);

  const handleApplyDraft = async () => {
    if (pendingCount === 0) {
      return;
    }
    setLoading(true);
    setNotice(null);
    try {
      const payload: Record<string, string> = {};
      for (const k of pendingKeys) {
        payload[k] = draftSettings[k];
      }
      const res = await updateGameSettings(game.exe_dir, payload, way);
      if (!res.ok) {
        setNotice({ text: res.error || "Failed to save settings.", isError: true });
        return;
      }
      const newSaved = res.settings ?? { ...savedSettings, ...payload };
      setSavedSettings(newSaved);
      setDraftSettings({});
      if (res.live_state) {
        setLiveState(res.live_state);
      }
      if (res.has_helixsr_ini !== undefined) {
        setHasHelixsrIni(Boolean(res.has_helixsr_ini));
      }
      if (res.fsr_upscaler !== undefined) {
        setFsrUpscaler(res.fsr_upscaler ?? null);
      }
      if (res.preset_k_available !== undefined) {
        setPresetKAvailable(Boolean(res.preset_k_available));
      }
      if (way === "scaler" && res.live_applied) {
        if (res.live_state?.upscaler_active === false) {
          setNotice({
            text: `Applied ${pendingKeys.length} change(s). Enable DLSS, FSR, or XeSS in-game to see it on screen.`,
          });
        } else {
          setNotice({ text: `Applied ${pendingKeys.length} change(s) live.` });
        }
      } else if (way === "scaler" && res.live_sent && res.live_state?.connected) {
        setNotice({
          text: `Saved ${pendingKeys.length} change(s) to INI. Live apply was not confirmed by the game — check the in-game overlay or restart the game.`,
        });
      } else {
        setNotice({ text: `Saved ${pendingKeys.length} change(s).` });
      }
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : "Failed to save settings.",
        isError: true,
      });
    } finally {
      setLoading(false);
    }
  };

  const handleDiscardDraft = () => {
    setDraftSettings({});
    setDropdownSyncEpoch((n) => n + 1);
    setNotice(null);
  };

  const scheduleSliderUpdate = useCallback(
    (key: string, formattedValue: string) => {
      stageUpdates({ [key]: formattedValue });
      const existing = sliderTimersRef.current[key];
      if (existing !== undefined) {
        window.clearTimeout(existing);
      }
      sliderTimersRef.current[key] = window.setTimeout(() => {
        delete sliderTimersRef.current[key];
      }, 150);
    },
    [stageUpdates]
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
        setSavedSettings(res.settings);
        setDraftSettings({});
        setDropdownSyncEpoch((n) => n + 1);
      }
      if (res.live_state) {
        setLiveState(res.live_state);
      }
      const labels: Record<PresetId, string> = {
        deck_balanced: "Deck Balanced",
        deck_quality: "Deck Quality",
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

  const isDx11 = activeUpscalerKey === "Dx11Upscaler";
  const isVulkan = activeUpscalerKey === "VulkanUpscaler";

  const selectedModel = useMemo<UpscalerModelId>(() => {
    const key = activeUpscalerKey ?? "Dx12Upscaler";
    const raw = (currentSettings[key] ?? "auto").trim();
    const lower = raw.toLowerCase();
    const ffxIdx = (currentSettings.FfxUpscalerIndex ?? "0").trim().toLowerCase();
    const dlssModel = (currentSettings.DlssModel ?? "auto").trim().toLowerCase();

    if (lower === "hlx fsr 4 full") {
      return "hlx_fsr4_full";
    }
    if (lower === "dlss" || lower === "dlss_12" || lower === "dlssd") {
      return dlssModel === "k" && presetKAvailable ? "hlx_dlss_k" : "hlx_dlss";
    }
    if (lower === "ffx" || lower === "ffx_12" || lower === "fsr31_12") {
      return ffxIdx !== "" && ffxIdx !== "0" && ffxIdx !== "auto" ? "amd_fsr" : "hlx_fsr4";
    }
    if (lower === "xess" || lower === "xess_12") {
      return "xess";
    }
    if (lower.startsWith("fsr22") || lower.startsWith("fsr21") || lower === "fsr23") {
      return "fsr22";
    }
    return "auto";
  }, [activeUpscalerKey, currentSettings, presetKAvailable]);

  const includeFsr4Full = (!isDx11 && !isVulkan) || selectedModel === "hlx_fsr4_full";
  const includeDlss = !isVulkan || selectedModel === "hlx_dlss" || selectedModel === "hlx_dlss_k";
  const includeDlssK = includeDlss && (presetKAvailable || selectedModel === "hlx_dlss_k");

  const modelOptions = useMemo<SingleDropdownOption[]>(() => {
    const opts: SingleDropdownOption[] = [
      { data: "auto", label: "Auto (Default)" },
      { data: "hlx_fsr4", label: "HLX FSR 4" },
    ];
    if (includeFsr4Full) {
      opts.push({ data: "hlx_fsr4_full", label: "HLX FSR 4 Full" });
    }
    if (includeDlss) {
      opts.push({ data: "hlx_dlss", label: "HLX DLSS" });
      if (includeDlssK) {
        opts.push({ data: "hlx_dlss_k", label: "HLX DLSS (Preset K)" });
      }
    }
    opts.push({ data: "amd_fsr", label: "AMD FSR 3.1" });
    opts.push({ data: "xess", label: "Intel XeSS" });
    opts.push({ data: "fsr22", label: "AMD FSR 2.2" });
    return opts;
  }, [includeFsr4Full, includeDlss, includeDlssK]);

  const handleModelChange = (opt: SingleDropdownOption) => {
    markDropdownClosed();
    const modelId = String(opt.data) as UpscalerModelId;
    const patch: Record<string, string> = {};

    const applyApiUpscalers = (dx12: string, dx11: string, vk: string) => {
      if (activeUpscalerKey === "Dx11Upscaler") {
        patch.Dx11Upscaler = dx11;
      } else if (activeUpscalerKey === "VulkanUpscaler") {
        patch.VulkanUpscaler = vk;
      } else if (activeUpscalerKey === "Dx12Upscaler") {
        patch.Dx12Upscaler = dx12;
      } else {
        patch.Dx12Upscaler = dx12;
        patch.Dx11Upscaler = dx11;
        patch.VulkanUpscaler = vk;
      }
    };

    switch (modelId) {
      case "hlx_fsr4":
        applyApiUpscalers("ffx", "ffx_12", "ffx_12");
        patch.FfxUpscalerIndex = "0";
        break;
      case "hlx_fsr4_full":
        if (activeUpscalerKey === "Dx12Upscaler") {
          patch.Dx12Upscaler = "HLX FSR 4 Full";
        } else {
          patch.Dx12Upscaler = "HLX FSR 4 Full";
          patch.Dx11Upscaler = "ffx_12";
          patch.VulkanUpscaler = "ffx_12";
        }
        patch.FfxUpscalerIndex = "0";
        break;
      case "hlx_dlss":
        applyApiUpscalers("dlss", "dlss_12", "ffx_12");
        patch.HelixSRDlss = "true";
        patch.DlssModel = "e";
        break;
      case "hlx_dlss_k":
        applyApiUpscalers("dlss", "dlss_12", "ffx_12");
        patch.HelixSRDlss = "true";
        patch.DlssModel = "k";
        break;
      case "amd_fsr":
        applyApiUpscalers("ffx", "ffx_12", "ffx_12");
        patch.FfxUpscalerIndex = "1";
        break;
      case "xess":
        applyApiUpscalers("xess", "xess_12", "xess");
        break;
      case "fsr22":
        applyApiUpscalers("fsr22", "fsr22_12", "fsr22");
        break;
      case "auto":
      default:
        applyApiUpscalers("auto", "auto", "auto");
        patch.FfxUpscalerIndex = "0";
        patch.DlssModel = "auto";
        break;
    }

    setDraftSettings((prev) => {
      const next = { ...prev };
      for (const k of MODEL_DRAFT_KEYS) {
        delete next[k];
      }
      return { ...next, ...patch };
    });
    setNotice(null);
  };

  const overrideSharpness = parseBoolSetting(currentSettings.OverrideSharpness, false);
  const sharpnessValue = parseNumberSetting(currentSettings.Sharpness, 0.3, 0, 1);

  const sharpenerVal = normalizeChoice(currentSettings.Sharpener, SHARPENER_OPTIONS, "off");

  const disableOverlays = currentSettings.DisableOverlays?.trim().toLowerCase() === "false";

  if (way === "fsr") {
    return (
      <PanelSection title="HelixSR FSR 3.1 Drop-in Settings">
        {fsrUpscaler === "HLX FSR 4" && !hasHelixsrIni ? (
          <PanelSectionRow>
            <div
              style={{
                ...NOTICE_BOX_BASE_STYLE,
                backgroundColor: "rgba(26, 159, 255, 0.15)",
                border: "1px solid rgba(124, 199, 255, 0.4)",
                color: "#82c8ff",
              }}
            >
              HLX FSR 4 Drop-in Active — select AMD FSR 3 in-game (weights are embedded; no external
              INI required)
            </div>
          </PanelSectionRow>
        ) : (
          hasHelixsrIni && (
            <>
              <PanelSectionRow>
                <ButtonItem
                  layout="below"
                  disabled={loading || pendingCount === 0}
                  onClick={() => void handleApplyDraft()}
                >
                  {pendingCount === 0
                    ? "No Pending Changes"
                    : `Save ${pendingCount} Change(s) to INI`}
                </ButtonItem>
              </PanelSectionRow>
              {pendingCount > 0 && (
                <PanelSectionRow>
                  <ButtonItem layout="below" disabled={loading} onClick={handleDiscardDraft}>
                    Discard Changes
                  </ButtonItem>
                </PanelSectionRow>
              )}
              <PanelSectionRow>
                <div style={{ padding: "4px 0 8px", maxWidth: "100%", boxSizing: "border-box" }}>
                  <span
                    style={{
                      display: "inline-block",
                      maxWidth: "100%",
                      boxSizing: "border-box",
                      padding: "3px 8px",
                      borderRadius: "10px",
                      fontSize: "11px",
                      fontWeight: 600,
                      backgroundColor: "rgba(255, 255, 255, 0.08)",
                      border: "1px solid rgba(255, 255, 255, 0.16)",
                      color: "#cfd4d8",
                      overflowWrap: "anywhere",
                    }}
                  >
                    Saved to helixsr.ini (Applies on Launch)
                  </span>
                </div>
              </PanelSectionRow>

              <PanelSectionRow>
                <GuardedDropdownItem
                  key={`sharpener-${dropdownSyncEpoch}`}
                  label="Sharpener"
                  rgOptions={SHARPENER_OPTIONS}
                  selectedOption={sharpenerVal}
                  disabled={loading}
                  onMenuOpened={markDropdownOpen}
                  onChange={(opt) => {
                    markDropdownClosed();
                    stageUpdates({ Sharpener: String(opt.data) });
                  }}
                />
              </PanelSectionRow>

              {sharpenerVal !== "off" && (
                <PanelSectionRow>
                  <SliderField
                    label="Sharpness"
                    value={sharpnessValue}
                    min={0}
                    max={1}
                    step={0.05}
                    showValue={true}
                    disabled={loading}
                    onChange={(val) => scheduleSliderUpdate("Sharpness", val.toFixed(2))}
                  />
                </PanelSectionRow>
              )}
            </>
          )
        )}

        {notice && (
          <PanelSectionRow>
            <div
              style={{
                ...NOTICE_BOX_BASE_STYLE,
                backgroundColor: notice.isError
                  ? "rgba(229, 57, 53, 0.16)"
                  : "rgba(76, 175, 80, 0.15)",
                border: `1px solid ${
                  notice.isError ? "rgba(229, 57, 53, 0.45)" : "rgba(76, 175, 80, 0.4)"
                }`,
                color: notice.isError ? "#ff8a80" : "#a5d6a7",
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
  const displayModel = formatFriendlyModel(liveState.active_model || liveState.backend);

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
              maxWidth: "100%",
              boxSizing: "border-box",
            }}
          >
            <span
              style={{
                display: "inline-flex",
                flexWrap: "wrap",
                alignSelf: "flex-start",
                alignItems: "center",
                gap: "6px",
                maxWidth: "100%",
                boxSizing: "border-box",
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
                overflowWrap: "anywhere",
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

            {(liveState.api || displayModel) && (
              <div
                style={{
                  fontSize: "12px",
                  color: "#9aa0a6",
                  overflowWrap: "anywhere",
                  wordBreak: "break-word",
                }}
              >
                {liveState.api ? `API: ${liveState.api.toUpperCase()}` : ""}
                {liveState.api && displayModel ? " · " : ""}
                {displayModel ? `Model: ${displayModel}` : ""}
              </div>
            )}

            {liveReady && liveState.upscaler_active === false && (
              <div
                style={{
                  ...NOTICE_BOX_BASE_STYLE,
                  padding: "6px 8px",
                  backgroundColor: "rgba(255, 183, 77, 0.14)",
                  border: "1px solid rgba(255, 183, 77, 0.4)",
                  color: "#ffcc80",
                  fontSize: "11px",
                }}
              >
                Enable DLSS, FSR, or XeSS in-game to activate upscaling.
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
      </PanelSection>

      <PanelSection title="Upscaling">
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={loading || pendingCount === 0}
            onClick={() => void handleApplyDraft()}
          >
            {pendingCount === 0
              ? "No Pending Changes"
              : liveReady
                ? `Apply ${pendingCount} Change(s) Live`
                : `Apply ${pendingCount} Change(s)`}
          </ButtonItem>
        </PanelSectionRow>

        <PanelSectionRow>
          <GuardedDropdownItem
            key={`model-${activeUpscalerKey ?? "any"}-${presetKAvailable ? "k" : "e"}-${dropdownSyncEpoch}`}
            label={
              activeUpscalerKey && liveState.api
                ? `Upscaler Model (${liveState.api.toUpperCase()})`
                : "Upscaler Model"
            }
            rgOptions={modelOptions}
            selectedOption={selectedModel}
            disabled={loading}
            onMenuOpened={markDropdownOpen}
            onChange={handleModelChange}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <ToggleField
            label="Override Sharpness"
            checked={overrideSharpness}
            disabled={loading}
            onChange={(checked) =>
              stageUpdates({
                OverrideSharpness: formatBoolSetting(checked, currentSettings.OverrideSharpness),
              })
            }
          />
        </PanelSectionRow>

        {overrideSharpness && (
          <PanelSectionRow>
            <SliderField
              label="Sharpness"
              value={sharpnessValue}
              min={0}
              max={1}
              step={0.05}
              showValue={true}
              disabled={loading}
              onChange={(val) => scheduleSliderUpdate("Sharpness", val.toFixed(2))}
            />
          </PanelSectionRow>
        )}

        {pendingCount > 0 && (
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={loading} onClick={handleDiscardDraft}>
              Discard Changes
            </ButtonItem>
          </PanelSectionRow>
        )}
      </PanelSection>

      <PanelSection title="Overlay & Input">
        <PanelSectionRow>
          <ToggleField
            label="Steam Input Fix"
            description="Fixes stuck controls (restart)"
            checked={disableOverlays}
            disabled={loading}
            onChange={(checked) =>
              stageUpdates({ DisableOverlays: checked ? "false" : "auto" })
            }
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <ButtonItem layout="below" disabled={togglingOverlay} onClick={handleToggleOverlay}>
            {togglingOverlay ? "Toggling Overlay..." : "Toggle In-Game Menu (Insert)"}
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>

      {notice && (
        <PanelSection title="Notice">
          <PanelSectionRow>
            <div
              style={{
                ...NOTICE_BOX_BASE_STYLE,
                backgroundColor: notice.isError
                  ? "rgba(229, 57, 53, 0.16)"
                  : "rgba(76, 175, 80, 0.15)",
                border: `1px solid ${
                  notice.isError ? "rgba(229, 57, 53, 0.45)" : "rgba(76, 175, 80, 0.4)"
                }`,
                color: notice.isError ? "#ff8a80" : "#a5d6a7",
              }}
            >
              {notice.text}
            </div>
          </PanelSectionRow>
        </PanelSection>
      )}
    </>
  );
}
