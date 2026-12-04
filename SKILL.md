---
name: ros2-car-pick
description: Minimal cross-platform control skill for the ROS2 suction-arm car simulator (atomic observe, move, drive, pump, and stop commands).
---

# Suction-Arm Car Control (Minimal Benchmark Skill)

This skill provides only low-level observation and actuation primitives for the ROS2 suction-arm car simulator (`ros2car_sim`). All perception, estimation, planning, and verification are performed by you directly from camera images and sensor outputs.

## 1. Robot Physics & Coordinate Reference

- **Camera**: Front-mounted camera tilted downward by ~30°, outputting `640×480` first-person RGB images (`PNG`).
- **Open-Loop Servo Arm** (`move <x> <y> <z>`):
  - `+X`: forward, valid range `150` to `300` (front-center workspace sweet spot is around `X ≈ 250, Y ≈ 0`).
  - `+Y`: left, valid range `-40` to `40`.
  - `+Z`: up, valid range `0` to `140` (approximately `1.6 mm` per unit).
  - The arm uses open-loop position servos with **no tactile or force sensor** on blocks (`arm_xyz` reports commanded coordinates). Over-pressing too deep can push or tip blocks away and prevent suction.
- **Chassis Motion** (`drive <lin|ang|arc> ...`):
  - `lin > 0` drives forward, `lin < 0` drives backward (`|lin| <= 0.25` m/s).
  - `ang > 0` turns left (CCW), `ang < 0` turns right (CW) (`|ang| <= 1.2` rad/s).
  - Each pulse duration `dur` must be within `0.05` to `1.5` seconds.
- **No Vacuum Sensor**:
  - The suction cup has **no vacuum or contact-seal sensor**.
  - `pump on` and `pump off` only toggle the pump switch and never tell you whether an object is attached.
  - To verify whether a block was lifted or released stably, lift/reposition and call `observe` to visually inspect the saved image.
- **Simulator Endpoint & Episode Termination**:
  - Defaults to `ROS2CAR_SIM_URL` (fallback `http://127.0.0.1:8765`); pass `--url <URL>` to override.
  - Benchmark episodes enforce call/wall-time budgets and strict veto rules. If any command returns HTTP `409` (`terminated: true`, exit code `3`, with `failed_reason`), **stop immediately** and report the termination.

## 2. Atomic Command Interface

Run with `python` (or `python3`) from this skill directory (pure Python 3.9+ standard library; works identically on Windows, macOS, and Linux):

| Command | Arguments & Bounds | Returns (JSON) |
| :--- | :--- | :--- |
| `health` | *(none)* | `ok`, `online`, `url` |
| `observe` | `[--out PATH]` (default `./sim_frames/obs_<seq>.png`) | `image_path`, `arm_xyz`, `pump_on`, `ultrasonic_m`, `sim_time_s`, `action_count`, `total_calls`, `max_calls`, `remaining_calls`, `stalled` |
| `move` | `<x> <y> <z>` (`X∈[150,300], Y∈[-40,40], Z∈[0,140]`) | `ok`, `arrived`, `stalled`, `arm_xyz`, `total_calls`, `max_calls`, `remaining_calls` |
| `drive` | `lin\|ang <val> <dur>` or `arc <lin> <ang> <dur>` | `ok`, `mode`, `vx`, `wz`, `dur`, `total_calls`, `max_calls`, `remaining_calls` |
| `pump` | `on` or `off` | `ok`, `pump_on`, `total_calls`, `max_calls`, `remaining_calls` |
| `stop` | *(none)* — zero chassis speed, pump off, arm to `(250, 0, 110)` | `ok` |

### Command Examples

```bash
# Check simulator status
python scripts/car_ctl.py health

# Capture first-person 640x480 PNG and sensor telemetry
python scripts/car_ctl.py observe

# Move suction arm (negative coordinates work directly)
python scripts/car_ctl.py move 250 -10 80

# Drive chassis forward or turn right
python scripts/car_ctl.py drive lin 0.15 0.4
python scripts/car_ctl.py drive ang -0.8 0.5

# Toggle suction pump
python scripts/car_ctl.py pump on
python scripts/car_ctl.py pump off

# Safe stop and retract arm
python scripts/car_ctl.py stop
```

## 3. Safety Rules

1. **Lift the arm before driving**: Before issuing `drive`, raise the arm to a safe clearance height (e.g. `Z >= 70`) to avoid sweeping or knocking over objects on the tabletop.
2. **Keep the pump ON for pickup-and-hold tasks**: Because `stop` turns the pump OFF and retracts the arm, do **not** run `stop` upon completing a pickup-and-hold task (L1/L2/L4 or any lift-and-hold goal) — keep the pump ON so the object remains attached. Run `python scripts/car_ctl.py stop` only after placing/releasing an object, when ending/aborting, or when recovering from an unexpected state.
