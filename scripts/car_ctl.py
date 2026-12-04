#!/usr/bin/env python3
"""Minimal zero-dependency CLI for controlling the ROS2 suction-arm car simulator.

Pure Python 3.9+ standard library only. Exposes atomic observation and control
commands with strict local safety bounds and anti-cheat telemetry filtering.
"""

import argparse
import json
import math
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_SIM_URL = "http://127.0.0.1:8765"

X_MIN, X_MAX = 150.0, 300.0
Y_MIN, Y_MAX = -40.0, 40.0
Z_MIN, Z_MAX = 0.0, 140.0

MAX_LIN_SPEED = 0.25
MAX_ANG_SPEED = 1.2
MIN_DRIVE_DUR = 0.05
MAX_DRIVE_DUR = 1.5

SAFE_HOME_XYZ = (250.0, 0.0, 110.0)
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_NEG_NUM_RE = re.compile(r"^-\d+(?:\.\d+)?$")


def _normalize_url(raw_url):
    url = str(raw_url or DEFAULT_SIM_URL).strip().rstrip("/")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid simulator URL: {raw_url!r}")
    return url


def _http_request(base_url, method, path, payload=None, timeout=8.0):
    url = f"{base_url}{path}"
    headers = {"Accept": "*/*"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        body = b""
        try:
            body = exc.read()
        except Exception:
            pass
        return exc.code, body
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Connection failed ({url}): {exc.reason}") from exc


def _http_json(base_url, method, path, payload=None, timeout=8.0):
    status, raw = _http_request(base_url, method, path, payload=payload, timeout=timeout)
    text = raw.decode("utf-8", errors="replace").strip()
    data = None
    if text:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = {"raw": text}
    return status, data


def _extract_arm_xyz(raw):
    if not isinstance(raw, dict):
        return None
    cand = raw.get("arm_cmd_xyz")
    if cand is None:
        cand = raw.get("arm_actual_xyz")
    if cand is None:
        cand = raw.get("arm_xyz")
    if isinstance(cand, (list, tuple)) and len(cand) >= 3:
        vals = []
        for v in cand[:3]:
            fv = float(v)
            if not math.isfinite(fv):
                return None
            vals.append(round(fv, 2))
        return vals
    return None


def _opt_float(raw, key, digits=4):
    if not isinstance(raw, dict):
        return None
    val = raw.get(key)
    if val is None:
        return None
    try:
        fv = float(val)
    except (TypeError, ValueError):
        return None
    return round(fv, digits) if math.isfinite(fv) else None


def _opt_int(raw, key):
    if not isinstance(raw, dict):
        return None
    val = raw.get(key)
    if val is None or isinstance(val, bool):
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


class EpisodeTerminatedError(RuntimeError):
    """Raised when the simulator rejects a call with HTTP 409 (episode terminated)."""

    def __init__(self, data=None):
        super().__init__("Episode terminated by benchmark judge")
        self.data = data if isinstance(data, dict) else {}


def _emit_terminated(data):
    d = data if isinstance(data, dict) else {}
    reason = str(d.get("failed_reason") or "EPISODE_TERMINATED")
    return _emit(
        {
            "ok": False,
            "terminated": True,
            "stop_now": True,
            "failed_reason": reason,
            "strict_score": d.get("strict_score", 0),
            "action_required": "STOP IMMEDIATELY. Do NOT call any more tools or car_ctl.py commands.",
            "error": (
                f"EPISODE TERMINATED ({reason}). STOP IMMEDIATELY - do NOT call any "
                "more tools or car_ctl.py commands, and report the termination now."
            ),
        },
        rc=3,
    )


def _attach_budget(payload, raw):
    """Copy non-sensitive call & wall-time budget counters when provided by the simulator."""
    if not isinstance(raw, dict):
        return payload
    for key in ("total_calls", "max_calls", "remaining_calls"):
        val = _opt_int(raw, key)
        if val is not None:
            payload[key] = val
    for key in ("wall_time_s", "max_wall_s", "remaining_wall_s"):
        val = _opt_float(raw, key, digits=2)
        if val is not None:
            payload[key] = val
    return payload


def _filter_telemetry(raw):
    """Strict whitelist filter: never leak ground truth or vacuum sensor fields."""
    if not isinstance(raw, dict):
        raw = {}
    pump_val = raw.get("pump_on")
    out = {
        "arm_xyz": _extract_arm_xyz(raw),
        "pump_on": bool(pump_val) if pump_val is not None else None,
        "ultrasonic_m": _opt_float(raw, "ultrasonic_m", digits=4),
        "sim_time_s": _opt_float(raw, "sim_time_s", digits=3),
        "action_count": _opt_int(raw, "action_count"),
        "stalled": bool(raw.get("stalled", False)),
    }
    return _attach_budget(out, raw)


def _fetch_telemetry(base_url, timeout=5.0):
    status, data = _http_json(base_url, "GET", "/api/agent/observation", timeout=timeout)
    if status == 409:
        raise EpisodeTerminatedError(data)
    if status == 200 and isinstance(data, dict):
        return _filter_telemetry(data)
    if status in (404, 405, 501):
        fb_status, fb_data = _http_json(base_url, "GET", "/api/state", timeout=timeout)
        if fb_status == 409:
            raise EpisodeTerminatedError(fb_data)
        if fb_status == 200 and isinstance(fb_data, dict):
            return _filter_telemetry(fb_data)
        raise RuntimeError(f"GET /api/state failed with HTTP {fb_status}")
    raise RuntimeError(f"GET /api/agent/observation failed with HTTP {status}")


def _next_obs_path(out_arg=None):
    if out_arg:
        p = Path(out_arg).expanduser().resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    frames_dir = (Path.cwd() / "sim_frames").resolve()
    frames_dir.mkdir(parents=True, exist_ok=True)
    max_seq = 0
    for entry in frames_dir.iterdir():
        if entry.is_file():
            m = re.match(r"^obs_(\d+)\.png$", entry.name)
            if m:
                max_seq = max(max_seq, int(m.group(1)))
    return frames_dir / f"obs_{max_seq + 1:04d}.png"


def _emit(payload, rc=0):
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return rc


def cmd_health(base_url):
    status, data = _http_json(base_url, "GET", "/api/health", timeout=4.0)
    if status != 200 or not isinstance(data, dict):
        return _emit(
            {"ok": False, "online": False, "url": base_url, "error": f"HTTP {status}"},
            rc=1,
        )
    if data.get("terminated"):
        return _emit_terminated(data)
    out = {
        "ok": bool(data.get("ok", True)),
        "online": True,
        "url": base_url,
    }
    if "version" in data:
        out["version"] = str(data["version"])
    fps = _opt_float(data, "fps", digits=1)
    if fps is not None:
        out["fps"] = fps
    return _emit(out, rc=0 if out["ok"] else 1)


def cmd_observe(base_url, out_arg=None):
    status, png_bytes = _http_request(base_url, "GET", "/api/frame.png", timeout=6.0)
    if status == 409:
        try:
            err_data = json.loads(png_bytes.decode("utf-8", errors="replace")) if png_bytes else {}
        except Exception:
            err_data = {}
        return _emit_terminated(err_data)
    if status != 200:
        return _emit({"ok": False, "error": f"GET /api/frame.png failed with HTTP {status}"}, rc=1)
    if not png_bytes or not png_bytes.startswith(PNG_MAGIC):
        return _emit({"ok": False, "error": "Invalid PNG data from /api/frame.png"}, rc=1)

    try:
        telemetry = _fetch_telemetry(base_url)
    except EpisodeTerminatedError as exc:
        return _emit_terminated(exc.data)

    out_path = _next_obs_path(out_arg)
    out_path.write_bytes(png_bytes)

    payload = {
        "ok": True,
        "image_path": str(out_path),
        "arm_xyz": telemetry["arm_xyz"],
        "pump_on": telemetry["pump_on"],
        "ultrasonic_m": telemetry["ultrasonic_m"],
        "sim_time_s": telemetry["sim_time_s"],
        "action_count": telemetry["action_count"],
        "stalled": telemetry["stalled"],
    }
    _attach_budget(payload, telemetry)
    return _emit(payload, rc=0)


def cmd_move(base_url, x, y, z):
    if not all(math.isfinite(v) for v in (x, y, z)):
        return _emit({"ok": False, "error": "x, y, z must be finite numbers"}, rc=2)
    if not (X_MIN <= x <= X_MAX):
        return _emit({"ok": False, "error": f"x={x} out of safe bounds [{X_MIN}, {X_MAX}]"}, rc=2)
    if not (Y_MIN <= y <= Y_MAX):
        return _emit({"ok": False, "error": f"y={y} out of safe bounds [{Y_MIN}, {Y_MAX}]"}, rc=2)
    if not (Z_MIN <= z <= Z_MAX):
        return _emit({"ok": False, "error": f"z={z} out of safe bounds [{Z_MIN}, {Z_MAX}]"}, rc=2)

    status, data = _http_json(
        base_url,
        "POST",
        "/api/arm_position",
        payload={"x": float(x), "y": float(y), "z": float(z), "wait": True, "timeout_s": 5.0},
        timeout=8.0,
    )
    if status == 409:
        return _emit_terminated(data)
    if status != 200 or not isinstance(data, dict):
        return _emit({"ok": False, "error": f"POST /api/arm_position failed with HTTP {status}"}, rc=1)

    arm_xyz = _extract_arm_xyz(data)
    if arm_xyz is None:
        arm_xyz = [round(float(x), 2), round(float(y), 2), round(float(z), 2)]
    payload = {
        "ok": bool(data.get("ok", True)),
        "arrived": bool(data.get("arrived", True)),
        "stalled": bool(data.get("stalled", False)),
        "arm_xyz": arm_xyz,
    }
    _attach_budget(payload, data)
    return _emit(payload, rc=0 if payload["ok"] else 1)


def cmd_drive(base_url, mode, params):
    mode = str(mode).strip().lower()
    if mode == "lin":
        if len(params) != 2:
            return _emit({"ok": False, "error": "drive lin requires <val> <dur>"}, rc=2)
        vx, wz, dur = float(params[0]), 0.0, float(params[1])
    elif mode == "ang":
        if len(params) != 2:
            return _emit({"ok": False, "error": "drive ang requires <val> <dur>"}, rc=2)
        vx, wz, dur = 0.0, float(params[0]), float(params[1])
    elif mode == "arc":
        if len(params) != 3:
            return _emit({"ok": False, "error": "drive arc requires <lin> <ang> <dur>"}, rc=2)
        vx, wz, dur = float(params[0]), float(params[1]), float(params[2])
    else:
        return _emit({"ok": False, "error": f"invalid drive mode {mode!r}; expected lin, ang, or arc"}, rc=2)

    if not all(math.isfinite(v) for v in (vx, wz, dur)):
        return _emit({"ok": False, "error": "drive parameters must be finite numbers"}, rc=2)
    if abs(vx) > MAX_LIN_SPEED:
        return _emit({"ok": False, "error": f"|lin|={abs(vx)} exceeds limit {MAX_LIN_SPEED} m/s"}, rc=2)
    if abs(wz) > MAX_ANG_SPEED:
        return _emit({"ok": False, "error": f"|ang|={abs(wz)} exceeds limit {MAX_ANG_SPEED} rad/s"}, rc=2)
    if not (MIN_DRIVE_DUR <= dur <= MAX_DRIVE_DUR):
        return _emit(
            {"ok": False, "error": f"dur={dur} outside safe range [{MIN_DRIVE_DUR}, {MAX_DRIVE_DUR}] s"},
            rc=2,
        )

    status, data = _http_json(
        base_url,
        "POST",
        "/api/cmd_vel",
        payload={"vx": vx, "wz": wz, "ttl_s": dur},
        timeout=5.0,
    )
    if status == 409:
        return _emit_terminated(data)
    if status != 200:
        return _emit({"ok": False, "error": f"POST /api/cmd_vel failed with HTTP {status}"}, rc=1)

    try:
        time.sleep(dur * 1.15 + 0.15)
    finally:
        try:
            _http_json(
                base_url,
                "POST",
                "/api/cmd_vel",
                payload={"vx": 0.0, "wz": 0.0, "ttl_s": 0.2},
                timeout=3.0,
            )
        except Exception:
            pass

    payload = {
        "ok": True,
        "mode": mode,
        "vx": vx,
        "wz": wz,
        "dur": dur,
    }
    _attach_budget(payload, data)
    return _emit(payload, rc=0)


def cmd_pump(base_url, state_str):
    norm = str(state_str).strip().lower()
    if norm not in ("on", "off"):
        return _emit({"ok": False, "error": f"invalid pump state {state_str!r}; expected on or off"}, rc=2)
    on_flag = norm == "on"
    status, data = _http_json(
        base_url,
        "POST",
        "/api/pump",
        payload={"on": on_flag},
        timeout=5.0,
    )
    if status == 409:
        return _emit_terminated(data)
    if status != 200 or not isinstance(data, dict):
        return _emit({"ok": False, "error": f"POST /api/pump failed with HTTP {status}"}, rc=1)
    # Strictly filter out attached_block or any vacuum feedback fields
    payload = {
        "ok": bool(data.get("ok", True)),
        "pump_on": bool(data.get("pump_on", on_flag)),
    }
    _attach_budget(payload, data)
    return _emit(payload, rc=0 if payload["ok"] else 1)


def cmd_stop(base_url):
    errors = []
    try:
        st, data = _http_json(
            base_url,
            "POST",
            "/api/cmd_vel",
            payload={"vx": 0.0, "wz": 0.0, "ttl_s": 0.2},
            timeout=4.0,
        )
        if st == 409:
            return _emit_terminated(data)
        if st != 200:
            errors.append(f"cmd_vel HTTP {st}")
    except Exception as exc:
        errors.append(f"cmd_vel: {exc}")

    try:
        st, data = _http_json(
            base_url,
            "POST",
            "/api/pump",
            payload={"on": False},
            timeout=4.0,
        )
        if st == 409:
            return _emit_terminated(data)
        if st != 200:
            errors.append(f"pump HTTP {st}")
    except Exception as exc:
        errors.append(f"pump: {exc}")

    hx, hy, hz = SAFE_HOME_XYZ
    try:
        st, data = _http_json(
            base_url,
            "POST",
            "/api/arm_position",
            payload={"x": hx, "y": hy, "z": hz, "wait": True, "timeout_s": 5.0},
            timeout=8.0,
        )
        if st == 409:
            return _emit_terminated(data)
        if st != 200:
            errors.append(f"arm_position HTTP {st}")
    except Exception as exc:
        errors.append(f"arm_position: {exc}")

    if errors:
        return _emit({"ok": False, "error": "; ".join(errors)}, rc=1)
    return _emit({"ok": True}, rc=0)


def _extract_global_url(argv):
    """Extract --url from anywhere in argv so negative numbers work naturally in move/drive."""
    url_val = None
    rest = []
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--url":
            if i + 1 >= len(argv):
                raise ValueError("--url requires a value")
            url_val = argv[i + 1]
            i += 2
            continue
        if tok.startswith("--url="):
            url_val = tok.split("=", 1)[1]
            i += 1
            continue
        rest.append(tok)
        i += 1
    return url_val, rest


def _build_parser():
    ap = argparse.ArgumentParser(
        prog="car_ctl.py",
        description="Minimal simulator control CLI (health, observe, move, drive, pump, stop).",
    )
    ap.add_argument(
        "--url",
        default=None,
        help=f"Simulator base URL (default: env ROS2CAR_SIM_URL or {DEFAULT_SIM_URL})",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("health", help="Check whether simulator is online.")

    p_obs = sub.add_parser("observe", help="Capture 640x480 first-person PNG and legal sensor telemetry.")
    p_obs.add_argument("--out", default=None, help="Output PNG path (default: ./sim_frames/obs_<seq>.png)")

    p_mv = sub.add_parser("move", help="Move suction arm to (x, y, z) within safe bounds.")
    p_mv.add_argument("x", type=float, help="Forward X in [150, 300]")
    p_mv.add_argument("y", type=float, help="Left Y in [-40, 40]")
    p_mv.add_argument("z", type=float, help="Up Z in [0, 140]")

    p_dr = sub.add_parser("drive", help="Drive chassis: drive lin|ang <val> <dur> OR drive arc <lin> <ang> <dur>.")
    p_dr.add_argument("mode", choices=("lin", "ang", "arc"), help="Motion type")
    p_dr.add_argument("params", nargs="+", type=float, help="Speed(s) and duration in seconds")

    p_pm = sub.add_parser("pump", help="Turn suction pump on or off.")
    p_pm.add_argument("state", choices=("on", "off"), help="Pump state")

    sub.add_parser("stop", help="Stop chassis, turn pump off, and retract arm to (250, 0, 110).")
    return ap


def _protect_negative_numbers(tokens):
    """Insert '--' before positional args of move/drive when negative numbers are passed."""
    if not tokens:
        return tokens
    cmd = tokens[0]
    if cmd not in ("move", "drive"):
        return tokens
    if any(t in ("-h", "--help", "--") for t in tokens[1:]):
        return tokens
    if any(_NEG_NUM_RE.match(t) for t in tokens[1:]):
        return [cmd, "--", *tokens[1:]]
    return tokens


def main(argv=None):
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    try:
        url_override, stripped = _extract_global_url(raw_argv)
        protected = _protect_negative_numbers(stripped)
        parser = _build_parser()
        args = parser.parse_args(protected)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2
    except ValueError as exc:
        return _emit({"ok": False, "error": str(exc)}, rc=2)

    try:
        base_url = _normalize_url(url_override or os.environ.get("ROS2CAR_SIM_URL", DEFAULT_SIM_URL))
        if args.cmd == "health":
            return cmd_health(base_url)
        if args.cmd == "observe":
            return cmd_observe(base_url, out_arg=args.out)
        if args.cmd == "move":
            return cmd_move(base_url, args.x, args.y, args.z)
        if args.cmd == "drive":
            return cmd_drive(base_url, args.mode, args.params)
        if args.cmd == "pump":
            return cmd_pump(base_url, args.state)
        if args.cmd == "stop":
            return cmd_stop(base_url)
        return _emit({"ok": False, "error": f"unknown command: {args.cmd}"}, rc=2)
    except Exception as exc:
        return _emit({"ok": False, "error": str(exc)}, rc=1)


if __name__ == "__main__":
    sys.exit(main())
