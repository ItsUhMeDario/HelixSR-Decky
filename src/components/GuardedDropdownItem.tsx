import { useCallback, useEffect, useRef } from "react";
import { DropdownItem, type DropdownItemProps, type SingleDropdownOption } from "@decky/ui";
import {
  createDropdownReopenGuard,
  DEFAULT_DROPDOWN_REOPEN_LOCKOUT_MS,
  type DropdownInputEventLike,
} from "../utils/dropdownGuard";

export interface GuardedDropdownItemProps extends DropdownItemProps {
  reopenLockoutMs?: number;
}

const GUARDED_EVENT_TYPES = [
  "click",
  "vgp_onokbutton",
  "vgp_onbuttondown",
  "vgp_onbuttonup",
] as const;

function nowMs(): number {
  return typeof performance !== "undefined" && typeof performance.now === "function"
    ? performance.now()
    : Date.now();
}

/**
 * Wraps @decky/ui DropdownItem with a brief post-selection reopen lockout and
 * held-OK repeat suppression so casual A presses don't immediately reopen the menu.
 */
export function GuardedDropdownItem({
  reopenLockoutMs = DEFAULT_DROPDOWN_REOPEN_LOCKOUT_MS,
  onMenuWillOpen,
  onChange,
  ...rest
}: GuardedDropdownItemProps) {
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const lockoutMsRef = useRef(reopenLockoutMs);
  const guardRef = useRef(createDropdownReopenGuard(reopenLockoutMs));

  if (lockoutMsRef.current !== reopenLockoutMs) {
    lockoutMsRef.current = reopenLockoutMs;
    guardRef.current = createDropdownReopenGuard(reopenLockoutMs);
  }

  useEffect(() => {
    const el = wrapperRef.current;
    if (!el) {
      return;
    }

    const handleCaptureEvent = (event: Event) => {
      const customEvent = event as unknown as DropdownInputEventLike;
      if (guardRef.current.shouldBlockInputEvent(customEvent, nowMs())) {
        event.preventDefault();
        event.stopImmediatePropagation();
      }
    };

    for (const eventType of GUARDED_EVENT_TYPES) {
      el.addEventListener(eventType, handleCaptureEvent, { capture: true });
    }

    return () => {
      for (const eventType of GUARDED_EVENT_TYPES) {
        el.removeEventListener(eventType, handleCaptureEvent, { capture: true });
      }
    };
  }, []);

  const handleMenuWillOpen = useCallback(
    (showMenu: () => void) => {
      if (!guardRef.current.canOpenMenu(nowMs())) {
        return;
      }
      if (onMenuWillOpen) {
        onMenuWillOpen(showMenu);
        return;
      }
      if (typeof showMenu === "function") {
        showMenu();
      }
    },
    [onMenuWillOpen]
  );

  const handleChange = useCallback(
    (option: SingleDropdownOption) => {
      guardRef.current.markClosed(nowMs());
      onChange?.(option);
    },
    [onChange]
  );

  return (
    <div ref={wrapperRef} style={{ width: "100%" }}>
      <DropdownItem
        {...rest}
        onMenuWillOpen={handleMenuWillOpen}
        onChange={handleChange}
      />
    </div>
  );
}
