"""File-based live IPC bridge for running HelixSR game instances."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from .constants import LIVE_SETTING_KEYS

CMD_FILENAME = ".helixsr_decky_cmd.ini"
STATE_FILENAME = ".helixsr_decky_state.json"

_SEQ_LOCK = threading.Lock()
_LAST_SEQ_BY_DIR: dict[str, int] = {}
_LIVE_KEY_SET: frozenset[str] = frozenset(LIVE_SETTING_KEYS)


def _format_cmd_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _read_seq_from_cmd(cmd_path: Path) -> int:
    if not cmd_path.is_file():
        return 0
    try:
        for line in cmd_path.read_text(encoding="utf-8", errors="replace").splitlines():
            stripped = line.strip()
            if stripped.lower().startswith("seq="):
                return int(stripped.split("=", 1)[1].strip())
    except (OSError, ValueError):
        pass
    return 0


def _read_seq_from_state(state_path: Path) -> int:
    if not state_path.is_file():
        return 0
    try:
        data = json.loads(state_path.read_text(encoding="utf-8", errors="replace"))
        if isinstance(data, dict) and data.get("last_seq") is not None:
            return int(data["last_seq"])
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        pass
    return 0


def _next_seq(exe_dir: Path) -> int:
    try:
        key = str(exe_dir.resolve())
    except OSError:
        key = str(exe_dir)

    with _SEQ_LOCK:
        in_mem = _LAST_SEQ_BY_DIR.get(key, 0)
        on_disk_cmd = _read_seq_from_cmd(exe_dir / CMD_FILENAME)
        on_disk_state = _read_seq_from_state(exe_dir / STATE_FILENAME)
        next_val = max(in_mem, on_disk_cmd, on_disk_state, 0) + 1
        _LAST_SEQ_BY_DIR[key] = next_val
        return next_val


def _atomic_write_cmd(cmd_path: Path, content: str) -> None:
    cmd_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{cmd_path.name}.",
        suffix=".tmp",
        dir=str(cmd_path.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, cmd_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def send_live_update(exe_dir: Path, changes: dict[str, Any]) -> dict[str, Any]:
    """Filter live-safe keys and atomically write an apply command for HelixSR."""
    filtered: list[tuple[str, str]] = []
    for key, val in changes.items():
        if key in _LIVE_KEY_SET and val is not None:
            filtered.append((key, _format_cmd_value(val)))

    if not filtered:
        return {"sent": False, "seq": 0}

    seq = _next_seq(exe_dir)
    lines = [f"seq={seq}", "action=apply"]
    for key, val_str in filtered:
        lines.append(f"{key}={val_str}")
    payload = "\n".join(lines) + "\n"

    _atomic_write_cmd(exe_dir / CMD_FILENAME, payload)
    return {"sent": True, "seq": seq}


def send_toggle_overlay(exe_dir: Path) -> dict[str, Any]:
    """Atomically send a toggle_overlay command to the running HelixSR instance."""
    seq = _next_seq(exe_dir)
    payload = f"seq={seq}\naction=toggle_overlay\n"
    _atomic_write_cmd(exe_dir / CMD_FILENAME, payload)
    return {"sent": True, "seq": seq}


def wait_for_live_ack(
    exe_dir: Path,
    seq: int,
    timeout_sec: float = 0.65,
    poll_sec: float = 0.05,
) -> dict[str, Any]:
    """Wait briefly for HelixSRDeckyBridge.asi to acknowledge seq in state JSON."""
    state = read_live_state(exe_dir)
    if seq <= 0 or not (state.get("connected") and state.get("live_supported")):
        return {**state, "ack_confirmed": False}
    if int(state.get("last_seq") or 0) >= seq:
        return {**state, "ack_confirmed": True}

    deadline = time.monotonic() + max(0.0, timeout_sec)
    while time.monotonic() < deadline:
        time.sleep(poll_sec)
        state = read_live_state(exe_dir)
        if not (state.get("connected") and state.get("live_supported")):
            return {**state, "ack_confirmed": False}
        if int(state.get("last_seq") or 0) >= seq:
            return {**state, "ack_confirmed": True}

    return {**state, "ack_confirmed": int(state.get("last_seq") or 0) >= seq}


def read_live_state(exe_dir: Path, max_age_sec: float = 5.0) -> dict[str, Any]:
    """Read and validate the live bridge state JSON written by HelixSR."""
    default_state: dict[str, Any] = {
        "connected": False,
        "live_supported": False,
        "upscaler_active": False,
        "pid": None,
        "api": "",
        "active_backend": "",
        "active_model": "",
        "last_seq": 0,
        "last_status": "",
        "last_error": "",
    }

    state_path = exe_dir / STATE_FILENAME
    try:
        st = state_path.stat()
    except OSError:
        return default_state

    fresh = (time.time() - st.st_mtime) <= max_age_sec

    try:
        raw = json.loads(state_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return default_state

    if not isinstance(raw, dict):
        return default_state

    connected = bool(fresh and raw.get("connected", True))
    live_supported = bool(raw.get("live_supported", False)) if connected else False

    raw_pid = raw.get("pid")
    try:
        pid = int(raw_pid) if raw_pid is not None else None
    except (TypeError, ValueError):
        pid = None

    raw_seq = raw.get("last_seq", 0)
    try:
        last_seq = int(raw_seq) if raw_seq is not None else 0
    except (TypeError, ValueError):
        last_seq = 0

    return {
        "connected": connected,
        "live_supported": live_supported,
        "upscaler_active": bool(raw.get("upscaler_active", False)) if connected else False,
        "pid": pid,
        "api": str(raw.get("api") or ""),
        "active_backend": str(raw.get("active_backend") or ""),
        "active_model": str(raw.get("active_model") or ""),
        "last_seq": last_seq,
        "last_status": str(raw.get("last_status") or ""),
        "last_error": str(raw.get("last_error") or ""),
    }
