const ENV_VAR_TOKEN_RE = /^[A-Za-z_][A-Za-z0-9_]*=/;
const WINEDLL_PREFIX = "WINEDLLOVERRIDES=";

/**
 * Normalize a DLL filename (e.g. `"dxgi.dll"` or `"DXGI"`) to its lowercase stem (`"dxgi"`).
 */
export function normalizeDllStem(dllName: string): string {
  return dllName.trim().toLowerCase().replace(/\.dll$/i, "");
}

/**
 * Split a launch-options string on whitespace while preserving single- and double-quoted segments.
 */
function tokenizeLaunchOptions(input: string): string[] {
  const tokens: string[] = [];
  let current = "";
  let quote: '"' | "'" | null = null;

  for (let i = 0; i < input.length; i += 1) {
    const ch = input[i];
    if (quote !== null) {
      current += ch;
      if (ch === quote && input[i - 1] !== "\\") {
        quote = null;
      }
      continue;
    }

    if (ch === '"' || ch === "'") {
      quote = ch;
      current += ch;
      continue;
    }

    if (/\s/.test(ch)) {
      if (current.length > 0) {
        tokens.push(current);
        current = "";
      }
      continue;
    }

    current += ch;
  }

  if (current.length > 0) {
    tokens.push(current);
  }

  return tokens;
}

/**
 * Extract semicolon-separated override entries from a `WINEDLLOVERRIDES=...` token.
 */
function parseWineDllEntries(token: string): string[] {
  let rawValue = token.slice(WINEDLL_PREFIX.length).trim();
  if (
    (rawValue.startsWith('"') && rawValue.endsWith('"')) ||
    (rawValue.startsWith("'") && rawValue.endsWith("'"))
  ) {
    rawValue = rawValue.slice(1, -1);
  }

  return rawValue
    .split(";")
    .map((entry) => entry.trim())
    .filter((entry) => entry.length > 0);
}

/**
 * Parse an override entry such as `dxgi=n,b` into its normalized DLL stem and mode.
 */
function parseOverrideEntry(entry: string): { stem: string; mode: string } {
  const eqIndex = entry.indexOf("=");
  if (eqIndex === -1) {
    return { stem: normalizeDllStem(entry), mode: "" };
  }
  const stem = normalizeDllStem(entry.slice(0, eqIndex));
  const mode = entry.slice(eqIndex + 1).trim().toLowerCase();
  return { stem, mode };
}

/**
 * Merge `<stem>=n,b` into `WINEDLLOVERRIDES` inside Steam launch options without
 * duplicating existing entries or clobbering other environment variables or `%command%` args.
 */
export function mergeWineDllOverrides(existing: string, dllName: string, extraEnvVars: string[] = []): string {
  const stem = normalizeDllStem(dllName);
  if (!stem) {
    return existing.trim();
  }

  if (extraEnvVars.length === 0) {
    const targetEntry = `${stem}=n,b`;
    const tokens = tokenizeLaunchOptions(existing);
    const overrideIdx = tokens.findIndex((t) => t.startsWith(WINEDLL_PREFIX));

    if (overrideIdx !== -1) {
      const entries = parseWineDllEntries(tokens[overrideIdx]);
      let replaced = false;
      const nextEntries = entries.map((entry) => {
        const parsed = parseOverrideEntry(entry);
        if (parsed.stem === stem) {
          replaced = true;
          return targetEntry;
        }
        return entry;
      });

      if (!replaced) {
        nextEntries.push(targetEntry);
      }

      tokens[overrideIdx] = `${WINEDLL_PREFIX}"${nextEntries.join(";")}"`;
    } else {
      const newToken = `${WINEDLL_PREFIX}"${targetEntry}"`;
      const cmdIdx = tokens.indexOf("%command%");
      if (cmdIdx !== -1) {
        tokens.splice(cmdIdx, 0, newToken);
      } else {
        let insertIdx = 0;
        while (insertIdx < tokens.length && ENV_VAR_TOKEN_RE.test(tokens[insertIdx])) {
          insertIdx += 1;
        }
        tokens.splice(insertIdx, 0, newToken);
      }
    }

    if (!tokens.includes("%command%")) {
      let cmdInsertIdx = 0;
      while (cmdInsertIdx < tokens.length && ENV_VAR_TOKEN_RE.test(tokens[cmdInsertIdx])) {
        cmdInsertIdx += 1;
      }
      tokens.splice(cmdInsertIdx, 0, "%command%");
    }

    return tokens.join(" ");
  }

  const targetEntry = `${stem}=n,b`;
  const tokens = tokenizeLaunchOptions(existing);
  const overrideIdx = tokens.findIndex((t) => t.startsWith(WINEDLL_PREFIX));

  if (overrideIdx !== -1) {
    const entries = parseWineDllEntries(tokens[overrideIdx]);
    const cleanExtraNames = extraEnvVars.map((e) => e.split("=")[0].trim().toLowerCase());
    const nextEntries = entries.filter((entry) => {
      const parsed = parseOverrideEntry(entry);
      if (cleanExtraNames.includes(parsed.stem)) {
        return false;
      }
      if (parsed.stem === stem) {
        return false;
      }
      return true;
    });
    nextEntries.push(targetEntry);
    tokens[overrideIdx] = `${WINEDLL_PREFIX}"${nextEntries.join(";")}"`;
  } else {
    const newToken = `${WINEDLL_PREFIX}"${targetEntry}"`;
    const cmdIdx = tokens.indexOf("%command%");
    if (cmdIdx !== -1) {
      tokens.splice(cmdIdx, 0, newToken);
    } else {
      let insertIdx = 0;
      while (insertIdx < tokens.length && ENV_VAR_TOKEN_RE.test(tokens[insertIdx])) {
        insertIdx += 1;
      }
      tokens.splice(insertIdx, 0, newToken);
    }
  }

  const cleanExtraNames = extraEnvVars.map((e) => e.split("=")[0].trim().toLowerCase());
  for (const envKey of cleanExtraNames) {
    let idx;
    while (
      (idx = tokens.findIndex((t) => t !== "%command%" && t.toLowerCase().startsWith(envKey + "="))) !==
      -1
    ) {
      tokens.splice(idx, 1);
    }
  }

  if (!tokens.includes("%command%")) {
    let cmdInsertIdx = 0;
    while (cmdInsertIdx < tokens.length && ENV_VAR_TOKEN_RE.test(tokens[cmdInsertIdx])) {
      cmdInsertIdx += 1;
    }
    tokens.splice(cmdInsertIdx, 0, "%command%");
  }

  const finalCmdIdx = tokens.indexOf("%command%");
  for (let i = extraEnvVars.length - 1; i >= 0; i--) {
    tokens.splice(finalCmdIdx, 0, extraEnvVars[i]);
  }

  return tokens.join(" ");
}

/**
 * Remove `<stem>=n,b` (or `<stem>=n` / `=b`) from `WINEDLLOVERRIDES` in Steam launch options.
 * Removes the `WINEDLLOVERRIDES=...` token if empty, and returns `""` if only `%command%` remains.
 */
export function removeWineDllOverrides(existing: string, dllName: string, extraEnvVars: string[] = []): string {
  const stem = normalizeDllStem(dllName);
  const tokens = tokenizeLaunchOptions(existing);
  const overrideIdx = tokens.findIndex((t) => t.startsWith(WINEDLL_PREFIX));
  if (overrideIdx !== -1) {
    const entries = parseWineDllEntries(tokens[overrideIdx]);
    const remaining = entries.filter((entry) => {
      const parsed = parseOverrideEntry(entry);
      if (stem && parsed.stem === stem) {
        return (
          parsed.mode !== "n,b" &&
          parsed.mode !== "b,n" &&
          parsed.mode !== "n" &&
          parsed.mode !== "b"
        );
      }
      return true;
    });

    if (remaining.length > 0) {
      tokens[overrideIdx] = `${WINEDLL_PREFIX}"${remaining.join(";")}"`;
    } else {
      tokens.splice(overrideIdx, 1);
    }
  }

  const cleanExtraNames = extraEnvVars.map((e) => e.split("=")[0].trim().toLowerCase());
  for (const envKey of cleanExtraNames) {
    let idx;
    while (
      (idx = tokens.findIndex((t) => t !== "%command%" && t.toLowerCase().startsWith(envKey + "="))) !==
      -1
    ) {
      tokens.splice(idx, 1);
    }
  }

  if (tokens.length === 0 || (tokens.length === 1 && tokens[0] === "%command%")) {
    return "";
  }

  return tokens.join(" ");
}

/**
 * Check whether `dllName` has an active override in `WINEDLLOVERRIDES`.
 */
export function hasDllOverride(existing: string, dllName: string): boolean {
  const stem = normalizeDllStem(dllName);
  if (!stem) {
    return false;
  }
  const tokens = tokenizeLaunchOptions(existing);
  const overrideIdx = tokens.findIndex((t) => t.startsWith(WINEDLL_PREFIX));
  if (overrideIdx === -1) {
    return false;
  }
  const entries = parseWineDllEntries(tokens[overrideIdx]);
  return entries.some((entry) => {
    const parsed = parseOverrideEntry(entry);
    if (parsed.stem !== stem) {
      return false;
    }
    const m = parsed.mode;
    return m === "n,b" || m === "b,n" || m === "n" || m === "b";
  });
}

/**
 * Check whether launch options contain unquoted shell metacharacters.
 */
export function hasUnsafeShellSyntax(existing: string): boolean {
  let quote: '"' | "'" | null = null;
  for (let i = 0; i < existing.length; i++) {
    const ch = existing[i];
    if (quote !== null) {
      if (ch === quote && existing[i - 1] !== "\\") {
        quote = null;
      }
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      continue;
    }
    if (ch === ";" || ch === "`") {
      return true;
    }
    if (ch === "|" || ch === "&") {
      return true;
    }
    if (ch === "$" && existing[i + 1] === "(") {
      return true;
    }
  }
  return false;
}

/**
 * Read live Steam launch options for an app ID via SteamClient.
 */
export async function readLiveSteamLaunchOptions(
  appId: number,
  fallback = "",
  timeoutMs = 1500
): Promise<string> {
  if (!Number.isFinite(appId) || appId <= 0) {
    return fallback;
  }
  const apps = (window as any)?.SteamClient?.Apps;
  if (!apps || typeof apps.RegisterForAppDetails !== "function") {
    return fallback;
  }
  return new Promise((resolve) => {
    let resolved = false;
    const timer = window.setTimeout(() => {
      if (!resolved) {
        resolved = true;
        try {
          reg?.unregister?.();
        } catch {}
        resolve(fallback);
      }
    }, timeoutMs);

    let reg: any = null;
    try {
      reg = apps.RegisterForAppDetails(appId, (details: any) => {
        if (!resolved) {
          resolved = true;
          window.clearTimeout(timer);
          try {
            reg?.unregister?.();
          } catch {}
          const opts = details?.strLaunchOptions ?? details?.launch_options ?? fallback;
          resolve(typeof opts === "string" ? opts : fallback);
        }
      });
    } catch {
      window.clearTimeout(timer);
      resolve(fallback);
    }
  });
}

/**
 * Safely update a Steam app's launch options via `SteamClient.Apps.SetAppLaunchOptions`.
 */
export async function setSteamLaunchOptions(appId: number, options: string): Promise<boolean> {
  if (!Number.isFinite(appId) || appId <= 0) {
    return false;
  }

  const setter = (window as any)?.SteamClient?.Apps?.SetAppLaunchOptions;
  if (typeof setter !== "function") {
    return false;
  }

  try {
    await Promise.resolve(setter(appId, options));
    return true;
  } catch {
    return false;
  }
}

/**
 * Copy text to the clipboard using SteamClient, navigator.clipboard, or a textarea fallback.
 */
export async function copyTextToClipboard(text: string): Promise<boolean> {
  const steamCopy = (window as any)?.SteamClient?.System?.CopyToClipboard;
  if (typeof steamCopy === "function") {
    try {
      await Promise.resolve(steamCopy(text));
      return true;
    } catch {
      // Fall back to standard browser clipboard APIs.
    }
  }

  if (typeof navigator !== "undefined" && typeof navigator.clipboard?.writeText === "function") {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Fall back to execCommand textarea copy.
    }
  }

  if (typeof document === "undefined" || !document.body) {
    return false;
  }

  try {
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.setAttribute("readonly", "");
    textarea.style.position = "fixed";
    textarea.style.left = "-9999px";
    textarea.style.top = "-9999px";
    textarea.style.opacity = "0";
    document.body.appendChild(textarea);
    textarea.focus();
    textarea.select();
    const copied = document.execCommand("copy");
    document.body.removeChild(textarea);
    return Boolean(copied);
  } catch {
    return false;
  }
}
