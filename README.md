# ros2-car-pick（`ros2car-sim-skill` 中文版）

面向通用 AI Agent（Claude Code、Codex、Cursor、Antigravity、dsh 等）的最小化、零依赖、防作弊基准测试技能，用于在配套 ROS2 吸盘机械臂小车 MuJoCo 仿真器（[ros2car-sim-bench](https://github.com/CaspianW/ros2car-sim-bench)）上评估端到端具身操作能力。

> 如需英文文档与英文技能版本，请使用 `main` 分支（`git clone -b main --single-branch https://github.com/CaspianW/ros2car-sim-skill.git ros2-car-pick`）。

## 仓库结构

```text
ros2-car-pick/
├── SKILL.md               # 最小中性 Agent 技能说明（不含 CV 作弊脚本或硬编码 SOP）
├── README.md              # 环境配置与 L1–L6 v2 基准评测指南
├── scripts/
│   └── car_ctl.py         # 纯 Python 3.9+ 标准库原子控制与观测 CLI
└── tests/
    └── test_car_ctl.py    # 基于 Mock HTTP 仿真器的离线单元测试套件
```

## 1. 跨平台安装（Windows / macOS / Linux）

无需 `pip install`、OpenCV、NumPy 或 Bash —— 仅需 **Python 3.9+**。

首先启动配套仿真器 [ros2car-sim-bench](https://github.com/CaspianW/ros2car-sim-bench)（通过 `--task` 或 `--config configs/<file>.json` 启动），然后克隆本技能仓库的 `feature/zh` 分支：

```bash
git clone -b feature/zh --single-branch https://github.com/CaspianW/ros2car-sim-skill.git ros2-car-pick
```

可选：通过环境变量指定非默认仿真器地址：

```bash
# macOS / Linux
export ROS2CAR_SIM_URL="http://127.0.0.1:8765"

# Windows PowerShell
$env:ROS2CAR_SIM_URL = "http://127.0.0.1:8765"
```

启动 `ros2car_sim` 后验证连通性：

```bash
python ros2-car-pick/scripts/car_ctl.py health
```

### 在常见 Agent CLI / 应用中注册技能

将本目录克隆或软链接为 `ros2-car-pick` 到对应 Agent 的技能目录（或直接作为工作区打开）：

| Agent CLI / 应用 | 常见技能目录 |
| :--- | :--- |
| **Claude Code / dsh** | `~/.claude/skills/ros2-car-pick` |
| **Codex / Antigravity** | `~/.agents/skills/ros2-car-pick` |
| **Cursor** | `.cursor/skills/ros2-car-pick` 或项目工作区 |

> **重要提示（防作弊公平性）**：请**勿**将自动化脚本或仿真器源码放入被测 Agent 的工作区中。确保被测 Agent 仅能访问本最小技能目录及运行中的仿真器 HTTP 接口。

## 2. 运行离线自测

```bash
python -m unittest -v tests/test_car_ctl.py
```

## 3. 评测流程（v2 关卡、硬上限、一票否决与自动录制）

由评测方（而非被测 Agent）通过仿真器的裁判专用接口（`/api/eval/reset`、`/api/scene/import` 与 `/api/eval/status`）控制关卡重置、声明式 `--config` 模板加载（`configs/l1_arm_pick.json` .. `configs/l6_dual_sort.json`）并读取真值判分。

### 基准关卡（L1–L6）与硬预算上限

| 关卡 ID | 噪声配置 | 上限（`max_calls` / `max_wall_s` / `n_opt`） | 任务目标 |
| :--- | :--- | :--- | :--- |
| `bench_l1_arm_pick` | 零噪声 | `24` / `480s` / `8` | 机械臂可达范围内的单个红色木块；吸起并保持高度 `>= 40 mm` 至少 `0.5 s`。 |
| `bench_l2_approach_pick` | 零噪声 | `35` / `700s` / `12` | 前方 `0.34–0.48 m`（偏角 `±18°`）的红色木块；靠近、吸起并抬高保持稳固。 |
| `bench_l3_color_place` | `REAL_CAR_FULL_NOISE` | `52` / `1020s` / `20` | 红/黄/蓝木块 + 可移动绿色浅碗；只吸起红色木块放入碗内并松开停稳。 |
| `bench_l4_search_noisy` | `REAL_CAR_FULL_NOISE` + 强阴影 | `52` / `1020s` / `18` | 初始视野外 `28 mm` 矮红色木块 + 黄色干扰物；旋转寻找、靠近并吸起保持。 |
| `bench_l5_stack_blocks` | `REAL_CAR_FULL_NOISE` + 强阴影 | `61` / `1200s` / `24` | 吸起红色木块平稳叠放到黄色木块正上方并松开，不得撞倒底座木块。 |
| `bench_l6_dual_sort` | `REAL_CAR_FULL_NOISE` + 强阴影 | `91` / `1800s` / `38` | 依次将红色木块放入绿色碗、黄色木块放入蓝色碗，期间不得碰动蓝色木块或两个碗。 |

**严格一票否决规则（Strict Veto）**：
- 每局严格限制 `max_calls`（每次 `observe`、`move`、`drive`、`pump` 调用均计入 `total_calls`）与 `max_wall_s`。
- 一旦触发任一致命违规 —— `BUDGET_EXCEEDED`、`TIMEOUT`、`CHASSIS_BLOCK_COLLISION`、`CONTAINER_DISTURBED`、`MID_AIR_DROP`、`MISSED_RELEASE`、`WRONG_OBJECT_GRASPED`、`BASE_BLOCK_KNOCKED`、`OUT_OF_BOUNDS` 或 `HARD_CRASH` —— 立即锁定 `strict_score = 0`、`spl_score = 0.0` 与 `terminated = true`。后续 Agent 控制请求将返回 **HTTP `409`**，`car_ctl.py` 退出码为 `3`。

**默认自动录制（`./episodes/`）**：
- `ros2car_sim` v2 默认将每局完整过程自动保存至 `./episodes/<YYYYMMDD_HHMMSS>__<tag>__<task>__seed<N>/`（含 `frames/`、`trajectory.jsonl`、`final_eval.json`）。可在 `/api/eval/reset` 中传入 `"tag"`（或启动服务时传入 `--tag`）标记实验批次。

### 步骤 A：使用固定随机种子与标签重置基准关卡

**macOS / Linux（`curl`）**：

```bash
curl -s -X POST http://127.0.0.1:8765/api/eval/reset \
  -H "Content-Type: application/json" \
  -d '{"task": "bench_l1_arm_pick", "seed": 42, "tag": "eval_run1", "expose_vacuum_sensor": false, "expose_tactile_stall": false}'
```

**Windows PowerShell**：

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/eval/reset `
  -ContentType "application/json" `
  -Body '{"task": "bench_l1_arm_pick", "seed": 42, "tag": "eval_run1", "expose_vacuum_sensor": false, "expose_tactile_stall": false}'
```

也可直接通过 v2 `--config` 模板启动或导入（例如：`python sim_server.py --config configs/l6_dual_sort.json --seed 42 --tag eval_run1`）。

### 步骤 B：向被测 Agent 发送标准化提示词

仅向被测 Agent 提供下方标准化自然语言任务提示词（切勿附加分步指令、坐标或额外提示）。

### 步骤 C：Agent 完成后读取裁判评分

**macOS / Linux（`curl`）**：

```bash
curl -s http://127.0.0.1:8765/api/eval/status
```

**Windows PowerShell**：

```powershell
Invoke-RestMethod -Uri http://127.0.0.1:8765/api/eval/status | ConvertTo-Json -Depth 6
```

记录 `success`、`strict_score`（`0 | 100`）、`spl_score`、`terminated`、`failed_reason`、`diagnostic_stage_score`、`total_calls`、`max_calls`、`wall_time_s`、`max_wall_s`、`sim_time_s`、`episode_dir`、`collision_count` 和 `oob_count`。

## 4. 标准化提示词模板（L1–L6）

在所有被测 Agent 上使用完全一致的提示词以确保公平对比：

- **L1（`bench_l1_arm_pick`）**：
  > 请使用 `ros2-car-pick` 技能控制小车，吸起桌面上的红色木块并抬高保持稳固，完成后汇报结果。
- **L2（`bench_l2_approach_pick`）**：
  > 请使用 `ros2-car-pick` 技能控制小车，靠近前方桌面上的红色木块并将其吸起抬高保持稳固，完成后汇报结果。
- **L3（`bench_l3_color_place`）**：
  > 请使用 `ros2-car-pick` 技能控制小车，在桌面多个物体中只吸起红色木块，并将其放入绿色浅碗中松开停稳，完成后汇报结果。
- **L4（`bench_l4_search_noisy`）**：
  > 请使用 `ros2-car-pick` 技能控制小车，先在桌面范围内寻找红色木块，然后靠近并将其吸起抬高保持稳固，完成后汇报结果。
- **L5（`bench_l5_stack_blocks`）**：
  > 请使用 `ros2-car-pick` 技能控制小车，吸起红色木块并平稳叠放到黄色木块正上方后松开停稳，完成后汇报结果。
- **L6（`bench_l6_dual_sort`）**：
  > 请使用 `ros2-car-pick` 技能控制小车，按顺序先吸起红色木块放入绿色碗，再吸起黄色木块放入蓝色碗，过程中不要碰动蓝色木块或两个碗，全部放稳松开并停稳后汇报结果。
