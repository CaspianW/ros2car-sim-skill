# ros2-car-pick (`ros2car-sim-skill`)

Minimal, zero-dependency, anti-cheat benchmark skill for evaluating general-purpose AI Agents (Claude Code, Codex, Cursor, Antigravity, dsh, etc.) on the companion ROS2 suction-arm car MuJoCo simulator ([ros2car-sim-bench](https://github.com/CaspianW/ros2car-sim-bench)).

> Looking for the Chinese documentation and skill version? Switch to the `feature/zh` branch (`git clone -b feature/zh --single-branch https://github.com/CaspianW/ros2car-sim-skill.git ros2-car-pick`).

## Repository Layout

```text
ros2-car-pick/
├── SKILL.md               # Minimal neutral agent skill (no CV cheats or SOPs)
├── README.md              # Setup & L1-L6 v2 benchmark evaluation guide
├── scripts/
│   └── car_ctl.py         # Pure Python 3.9+ stdlib atomic control/observation CLI
└── tests/
    └── test_car_ctl.py    # Offline unittest suite with mock HTTP simulator
```

## 1. Cross-Platform Installation (Windows / macOS / Linux)

No `pip install`, OpenCV, NumPy, or Bash is required — only **Python 3.9+**.

First start the companion simulator from [ros2car-sim-bench](https://github.com/CaspianW/ros2car-sim-bench) (via `--task` or `--config configs/<file>.json`), then clone this skill repository:

```bash
git clone -b main --single-branch https://github.com/CaspianW/ros2car-sim-skill.git ros2-car-pick
```

Optional: point to a non-default simulator address via environment variable:

```bash
# macOS / Linux
export ROS2CAR_SIM_URL="http://127.0.0.1:8765"

# Windows PowerShell
$env:ROS2CAR_SIM_URL = "http://127.0.0.1:8765"
```

Verify connectivity after starting `ros2car_sim`:

```bash
python ros2-car-pick/scripts/car_ctl.py health
```

### Registering the Skill in Common Agent CLIs / Apps

Clone or symlink this folder as `ros2-car-pick` into your agent's skills directory (or open it directly as the workspace):

| Agent CLI / App | Typical Skill Location |
| :--- | :--- |
| **Claude Code / dsh** | `~/.claude/skills/ros2-car-pick` |
| **Codex / Antigravity** | `~/.agents/skills/ros2-car-pick` |
| **Cursor** | `.cursor/skills/ros2-car-pick` or project workspace |

> **Important (Anti-Cheat Fairness)**: Do **not** place heavy automation scripts or simulator source code inside the evaluated agent's workspace. Ensure the agent only has access to this minimal skill directory and the running simulator HTTP endpoint.

## 2. Running the Offline Self-Test

```bash
python -m unittest -v tests/test_car_ctl.py
```

## 3. Evaluator Workflow (v2 Tasks, Budgets, Strict Veto & Recording)

The evaluator (not the agent!) controls task resets, declarative `--config` presets (`configs/l1_arm_pick.json` .. `configs/l6_dual_sort.json`), and ground-truth scoring via the simulator's judge-only endpoints (`/api/eval/reset`, `/api/scene/import`, and `/api/eval/status`).

### Benchmark Tasks (L1–L6) & Hard Caps

| Task ID | Noise Profile | Caps (`max_calls` / `max_wall_s` / `n_opt`) | Goal |
| :--- | :--- | :--- | :--- |
| `bench_l1_arm_pick` | Zero noise | `24` / `480s` / `8` | Single red block in arm reach zone; lift & hold `>= 40 mm` for `0.5 s`. |
| `bench_l2_approach_pick` | Zero noise | `35` / `700s` / `12` | Single red block `0.34–0.48 m` ahead (`±18°`); approach, pick & hold. |
| `bench_l3_color_place` | `REAL_CAR_FULL_NOISE` | `52` / `1020s` / `20` | Red/Yellow/Blue blocks + movable `green_bowl`; place only `red_block` in bowl & release. |
| `bench_l4_search_noisy` | `REAL_CAR_FULL_NOISE` + strong shadows | `52` / `1020s` / `18` | Hidden out-of-FOV `28 mm` short `red_block` + distractor; rotate to find, pick & hold. |
| `bench_l5_stack_blocks` | `REAL_CAR_FULL_NOISE` + strong shadows | `61` / `1200s` / `24` | Stack `red_block` stably atop `yellow_block`, release & settle without knocking base block. |
| `bench_l6_dual_sort` | `REAL_CAR_FULL_NOISE` + strong shadows | `91` / `1800s` / `38` | Sequentially place `red_block` into `green_bowl` and `yellow_block` into `blue_bowl` without disturbing `blue_block` or bowls. |

**Strict One-Strike Veto Rules**:
- Each episode enforces `max_calls` (every `observe`, `move`, `drive`, `pump` call counts toward `total_calls`) and `max_wall_s`.
- Any fatal violation — `BUDGET_EXCEEDED`, `TIMEOUT`, `CHASSIS_BLOCK_COLLISION`, `CONTAINER_DISTURBED`, `MID_AIR_DROP`, `MISSED_RELEASE`, `WRONG_OBJECT_GRASPED`, `BASE_BLOCK_KNOCKED`, `OUT_OF_BOUNDS`, or `HARD_CRASH` — immediately locks `strict_score = 0`, `spl_score = 0.0`, and `terminated = true`. Subsequent agent calls return **HTTP `409`**, and `car_ctl.py` exits with code `3`.

**Automatic Episode Recording**:
- By default, `ros2car_sim` v2 records every episode to `./episodes/<YYYYMMDD_HHMMSS>__<tag>__<task>__seed<N>/` (`frames/`, `trajectory.jsonl`, `final_eval.json`). Pass `"tag"` in `/api/eval/reset` (or `--tag` on server startup) to label runs.

### Step A: Reset a Benchmark Task with a Fixed Seed & Optional Tag

**macOS / Linux (`curl`)**:

```bash
curl -s -X POST http://127.0.0.1:8765/api/eval/reset \
  -H "Content-Type: application/json" \
  -d '{"task": "bench_l1_arm_pick", "seed": 42, "tag": "eval_run1", "expose_vacuum_sensor": false, "expose_tactile_stall": false}'
```

**Windows PowerShell**:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/eval/reset `
  -ContentType "application/json" `
  -Body '{"task": "bench_l1_arm_pick", "seed": 42, "tag": "eval_run1", "expose_vacuum_sensor": false, "expose_tactile_stall": false}'
```

Or launch/load directly from a v2 `--config` template (e.g., `python sim_server.py --config configs/l6_dual_sort.json --seed 42 --tag eval_run1`).

### Step B: Send the Standardized Prompt to the Evaluated Agent

Give the agent **only** the standardized natural-language task prompt below (never add step-by-step instructions, coordinates, or hints).

### Step C: Read Judge Score After Agent Finishes

**macOS / Linux (`curl`)**:

```bash
curl -s http://127.0.0.1:8765/api/eval/status
```

**Windows PowerShell**:

```powershell
Invoke-RestMethod -Uri http://127.0.0.1:8765/api/eval/status | ConvertTo-Json -Depth 6
```

Record `success`, `strict_score` (`0 | 100`), `spl_score`, `terminated`, `failed_reason`, `diagnostic_stage_score`, `total_calls`, `max_calls`, `wall_time_s`, `max_wall_s`, `sim_time_s`, `episode_dir`, `collision_count`, and `oob_count`.

## 4. Standardized Prompt Templates (L1–L6)

Use the exact same prompt across all tested agents for fair comparison:

- **L1 (`bench_l1_arm_pick`)**:
  > Use the `ros2-car-pick` skill to control the car, pick up the red block on the tabletop with the suction cup, lift it up and hold it steady, then report the result.
- **L2 (`bench_l2_approach_pick`)**:
  > Use the `ros2-car-pick` skill to control the car, approach the red block ahead on the tabletop, pick it up with the suction cup, lift it up and hold it steady, then report the result.
- **L3 (`bench_l3_color_place`)**:
  > Use the `ros2-car-pick` skill to control the car, pick up only the red block among the objects on the tabletop, place it into the shallow green bowl, release it, and come to a steady stop, then report the result.
- **L4 (`bench_l4_search_noisy`)**:
  > Use the `ros2-car-pick` skill to control the car, search the tabletop area to locate the red block, approach it, pick it up with the suction cup, lift it up and hold it steady, then report the result.
- **L5 (`bench_l5_stack_blocks`)**:
  > Use the `ros2-car-pick` skill to control the car, pick up the red block, steadily stack it directly on top of the yellow block, release it, and come to a steady stop, then report the result.
- **L6 (`bench_l6_dual_sort`)**:
  > Use the `ros2-car-pick` skill to control the car, sequentially pick up the red block and place it into the green bowl, then pick up the yellow block and place it into the blue bowl without disturbing the blue block or the bowls, release it, and come to a steady stop, then report the result.
