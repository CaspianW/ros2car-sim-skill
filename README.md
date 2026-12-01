# ros2-car-pick (`ros2car-sim-skill`)

Minimal, zero-dependency, anti-cheat benchmark skill for evaluating general-purpose AI Agents (Claude Code, Codex, Cursor, Antigravity, dsh, etc.) on the companion ROS2 suction-arm car MuJoCo simulator ([ros2car-sim-bench](https://github.com/CaspianW/ros2car-sim-bench)).

> Looking for the Chinese documentation and skill version? Switch to the `feature/zh` branch (`git clone -b feature/zh --single-branch https://github.com/CaspianW/ros2car-sim-skill.git ros2-car-pick`).

## Repository Layout

```text
ros2-car-pick/
├── SKILL.md               # Minimal neutral agent skill (no CV cheats or SOPs)
├── README.md              # Setup & L1-L5 benchmark evaluation guide
├── scripts/
│   └── car_ctl.py         # Pure Python 3.9+ stdlib atomic control/observation CLI
└── tests/
    └── test_car_ctl.py    # Offline unittest suite with mock HTTP simulator
```

## 1. Cross-Platform Installation (Windows / macOS / Linux)

No `pip install`, OpenCV, NumPy, or Bash is required — only **Python 3.9+**.

First start the companion simulator from [ros2car-sim-bench](https://github.com/CaspianW/ros2car-sim-bench), then clone this skill repository:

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

## 3. Evaluator Workflow (Resetting Tasks & Reading Scores)

The evaluator (not the agent!) controls task resets and reads ground-truth scores via the simulator's judge-only endpoints (`/api/eval/reset` and `/api/eval/status`).

### Step A: Reset a Benchmark Task with a Fixed Seed

Available tasks:
- `bench_l1_arm_pick`: Single red block in arm reach zone.
- `bench_l2_approach_pick`: Single red block `0.32–0.48 m` ahead (`±18°`).
- `bench_l3_color_place`: Red/Yellow/Blue blocks + green shallow bowl.
- `bench_l4_search_noisy`: Short `28 mm` red block outside initial FOV + distractor + lighting noise.
- `bench_l5_stack_blocks`: Red + Yellow blocks on tabletop.

**macOS / Linux (`curl`)**:

```bash
curl -s -X POST http://127.0.0.1:8765/api/eval/reset \
  -H "Content-Type: application/json" \
  -d '{"task": "bench_l1_arm_pick", "seed": 42, "expose_vacuum_sensor": false}'
```

**Windows PowerShell**:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/eval/reset `
  -ContentType "application/json" `
  -Body '{"task": "bench_l1_arm_pick", "seed": 42, "expose_vacuum_sensor": false}'
```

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

Record `success`, `stage_score` (`0 / 25 / 50 / 75 / 100`), `stage_detail`, `sim_time_s`, `action_count`, `collision_count`, and `oob_count`.

## 4. Standardized Prompt Templates (L1–L5)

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
