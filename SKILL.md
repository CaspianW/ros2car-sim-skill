---
name: ros2-car-pick
description: Minimal cross-platform control skill for the ROS2 suction-arm car simulator (atomic observe, move, drive, pump, and stop commands).
---

# Suction-Arm Car Control (Minimal Benchmark Skill)

This skill provides only low-level observation and actuation primitives for the ROS2 suction-arm car simulator (`ros2car_sim`). All perception, estimation, planning, and verification are performed by you directly from camera images and sensor outputs.

## 1. Robot Physics & Coordinate Reference

- **Camera**: Front-mounted camera tilted downward by ~24°, outputting `640×480` first-person RGB images (`PNG`).
- **Front Ultrasonic Sensor** (`ultrasonic_m`): Forward-facing rangefinder on the front bumper, reporting distance in meters to the nearest object ahead (blocks, bowls, or walls; `~0.02` to `4.0` m).
- **Open-Loop Servo Arm** (`move <x> <y> <z>`):
  - `+X`: forward, valid range `150` to `300` (front-center workspace sweet spot is around `X ≈ 250, Y ≈ 0`).
  - `+Y`: left, valid range `-40` to `40`.
  - `+Z`: up, valid range `0` to `140` (`Z ≈ 4` is tabletop height; approximately `1.6 mm` per unit).
  - The arm uses open-loop position servos with **no tactile or force sensor** on blocks (`arm_xyz` reports commanded coordinates). Over-pressing too deep can push or tip blocks away and prevent suction.
- **Chassis Motion** (`drive <lin|ang|arc> ...`):
  - `lin > 0` drives forward, `lin < 0` drives backward (`|lin| <= 0.25` m/s).
  - `ang > 0` turns left (CCW), `ang < 0` turns right (CW) (`|ang| <= 1.2` rad/s).
  - Each pulse duration `dur` must be within `0.05` to `1.5` seconds.
- **No Vacuum Sensor**:
  - The suction cup has **no vacuum or contact-seal sensor**.
  - `pump on` and `pump off` only toggle the pump switch and never tell you whether an object is attached.
  - To verify whether a block was lifted or released stably, lift/reposition and call `observe` to visually inspect the saved image.
- **Simulator Endpoint & Budget Telemetry**:
  - Defaults to `ROS2CAR_SIM_URL` (fallback `http://127.0.0.1:8765`); pass `--url <URL>` to override.
  - Every `observe`, `move`, `drive`, and `pump` response returns your live call and wall-clock budgets (`total_calls`, `max_calls`, `remaining_calls`, `wall_time_s`, `max_wall_s`, `remaining_wall_s`). The wall-clock timer starts on your first `car_ctl.py` call.

## 2. Atomic Command Interface

Run with `python` (or `python3`) from this skill directory (pure Python 3.9+ standard library; works identically on Windows, macOS, and Linux):

| Command | Arguments & Bounds | Returns (JSON) |
| :--- | :--- | :--- |
| `health` | *(none)* | `ok`, `online`, `url` |
| `observe` | `[--out PATH]` (default `./sim_frames/obs_<seq>.png`) | `image_path`, `arm_xyz`, `pump_on`, `ultrasonic_m`, `sim_time_s`, `action_count`, `stalled`, + budget (`total_calls`, `max_calls`, `remaining_calls`, `wall_time_s`, `max_wall_s`, `remaining_wall_s`) |
| `move` | `<x> <y> <z>` (`X∈[150,300], Y∈[-40,40], Z∈[0,140]`) | `ok`, `arrived`, `stalled`, `arm_xyz`, + budget fields |
| `drive` | `lin\|ang <val> <dur>` or `arc <lin> <ang> <dur>` | `ok`, `mode`, `vx`, `wz`, `dur`, + budget fields |
| `pump` | `on` or `off` | `ok`, `pump_on`, + budget fields |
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

## 4. Benchmark Scoring & Zero-Second-Chance Veto Rules

Episodes are scored strictly (`100` on pass, `0` on failure), with efficiency weighted by fewer calls (`SPL`). Triggering **any** of the following immediately locks score to `0` and terminates the episode (`HTTP 409`, `terminated: true`, `stop_now: true`, exit code `3`) — **stop immediately and do NOT call any more tools**:

1. **`BUDGET_EXCEEDED` / `TIMEOUT`**: Exceeding `max_calls` (`observe`/`move`/`drive`/`pump`) or `max_wall_s`.
2. **`CHASSIS_BLOCK_COLLISION`**: Ramming a tabletop block with the robot chassis so it tips `> 25°` or is pushed `> 80 mm` (light grazes do not immediately terminate, but disturb the block and cost recovery steps).
3. **`CONTAINER_DISTURBED`**: Displacing a target bowl `> 35 mm` or tilting it `> 18°`.
4. **`WRONG_OBJECT_GRASPED`**: Lifting a non-target/distractor block `>= 25 mm` above the tabletop.
5. **`BASE_BLOCK_KNOCKED`**: Tipping or displacing the base block `> 40 mm` in stacking tasks.
6. **`MID_AIR_DROP`**: Dropping or knocking loose a lifted block (`>= 35 mm` high) outside the target zone.
7. **`MISSED_RELEASE`**: Turning the pump OFF so a carried target block settles outside the target bowl or fails to stack stably on the base block (no second chance).
8. **`OUT_OF_BOUNDS` / `HARD_CRASH`**: Pushing any block off the tabletop, or colliding the arm/chassis hard into the wall or chassis `>= 2` times.
