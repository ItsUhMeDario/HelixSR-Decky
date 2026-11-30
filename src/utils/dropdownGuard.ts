export const DEFAULT_DROPDOWN_REOPEN_LOCKOUT_MS = 400;
export const GAMEPAD_BUTTON_OK = 1;

export interface DropdownInputEventLike {
  type: string;
  detail?: {
    button?: number;
    is_repeat?: boolean;
  } | null;
}

export interface DropdownReopenGuard {
  markClosed(nowMs: number): void;
  reset(): void;
  canOpenMenu(nowMs: number): boolean;
  shouldBlockInputEvent(event: DropdownInputEventLike, nowMs: number): boolean;
  getLockoutUntil(): number;
}

/**
 * Creates a reopen-lockout and gamepad-repeat guard for Steam GamepadUI dropdowns.
 */
export function createDropdownReopenGuard(
  lockoutMs: number = DEFAULT_DROPDOWN_REOPEN_LOCKOUT_MS
): DropdownReopenGuard {
  const normalizedLockoutMs = Math.max(0, lockoutMs);
  let lockoutUntil = 0;

  return {
    markClosed(nowMs: number): void {
      lockoutUntil = nowMs + normalizedLockoutMs;
    },

    reset(): void {
      lockoutUntil = 0;
    },

    canOpenMenu(nowMs: number): boolean {
      return nowMs >= lockoutUntil;
    },

    shouldBlockInputEvent(event: DropdownInputEventLike, nowMs: number): boolean {
      const isLockedOut = nowMs < lockoutUntil;
      const button = event.detail?.button;
      const isRepeat = Boolean(event.detail?.is_repeat);

      switch (event.type) {
        case "click":
          return isLockedOut;
        case "vgp_onokbutton":
          return isLockedOut || isRepeat;
        case "vgp_onbuttondown":
          return button === GAMEPAD_BUTTON_OK ? isLockedOut || isRepeat : false;
        case "vgp_onbuttonup":
          return button === GAMEPAD_BUTTON_OK ? isLockedOut : false;
        default:
          return false;
      }
    },

    getLockoutUntil(): number {
      return lockoutUntil;
    },
  };
}
