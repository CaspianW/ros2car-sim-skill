---
name: ros2-car-pick
description: ROS2 吸盘机械臂小车仿真器的最小跨平台控制技能（提供观测、移动机械臂、底盘行驶、气泵开关与急停等原子指令）。
---

# 吸盘机械臂小车控制（最小基准测试技能）

本技能仅为 ROS2 吸盘机械臂小车仿真器（`ros2car_sim`）提供底层观测与执行原语。所有视觉感知、状态估计、路径规划与结果验证均由你直接根据相机图像和传感器输出自主完成。

## 1. 机器人物理特性与坐标系参考

- **相机**：前置俯视相机（向下倾斜约 24°），输出 `640×480` 第一视角 RGB 图像（`PNG`）。
- **前置超声波测距**（`ultrasonic_m`）：安装于车头前缘的向前测距传感器，返回前方最近物体（木块、目标碗或墙壁）的距离（单位：米，范围约 `0.02` 至 `4.0` m）。
- **开环舵机机械臂**（`move <x> <y> <z>`）：
  - `+X`：前向，有效范围 `150` 至 `300`（正前方工作区最佳位置约为 `X ≈ 250, Y ≈ 0`）。
  - `+Y`：左向，有效范围 `-40` 至 `40`。
  - `+Z`：向上，有效范围 `0` 至 `140`（`Z ≈ 4` 为桌面高度；每单位约 `1.6 mm`）。
  - 机械臂采用开环位置舵机控制，对桌面物体**无触觉或力传感器**（`arm_xyz` 返回指令目标坐标）。下压过深可能推开或撞翻木块，导致无法形成有效吸附。
- **底盘运动**（`drive <lin|ang|arc> ...`）：
  - `lin > 0` 前进，`lin < 0` 后退（`|lin| <= 0.25` m/s）。
  - `ang > 0` 左转（逆时针），`ang < 0` 右转（顺时针）（`|ang| <= 1.2` rad/s）。
  - 单次脉冲持续时间 `dur` 必须在 `0.05` 至 `1.5` 秒之间。
- **无真空吸附传感器**：
  - 吸盘**没有真空度或接触密封传感器**。
  - `pump on` 和 `pump off` 仅控制气泵开关，绝不会返回是否已吸住物体。
  - 若需确认木块是否已被稳固吸起或释放，请抬升或调整位置后调用 `observe` 并直接查看保存的图像。
- **仿真器地址与预算遥测**：
  - 默认读取环境变量 `ROS2CAR_SIM_URL`（未设置时回退为 `http://127.0.0.1:8765`），任意子命令均可通过 `--url <URL>` 覆盖。
  - 每次执行 `observe`、`move`、`drive`、`pump` 均会返回实时步数与墙钟时间预算（`total_calls`、`max_calls`、`remaining_calls`、`wall_time_s`、`max_wall_s`、`remaining_wall_s`）；墙钟计时器从首次调用 `car_ctl.py` 起算。

## 2. 原子命令接口

在本技能目录下使用 `python`（或 `python3`）运行（仅依赖 Python 3.9+ 标准库，在 Windows、macOS 和 Linux 上行为一致）：

| 命令 | 参数与合法范围 | 返回字段（JSON） |
| :--- | :--- | :--- |
| `health` | *（无参数）* | `ok`, `online`, `url` |
| `observe` | `[--out PATH]`（默认 `./sim_frames/obs_<seq>.png`） | `image_path`, `arm_xyz`, `pump_on`, `ultrasonic_m`, `sim_time_s`, `action_count`, `stalled`, + 预算字段（`total_calls`, `max_calls`, `remaining_calls`, `wall_time_s`, `max_wall_s`, `remaining_wall_s`） |
| `move` | `<x> <y> <z>`（`X∈[150,300], Y∈[-40,40], Z∈[0,140]`） | `ok`, `arrived`, `stalled`, `arm_xyz`, + 预算字段 |
| `drive` | `lin\|ang <val> <dur>` 或 `arc <lin> <ang> <dur>` | `ok`, `mode`, `vx`, `wz`, `dur`, + 预算字段 |
| `pump` | `on` 或 `off` | `ok`, `pump_on`, + 预算字段 |
| `stop` | *（无参数）* — 底盘归零、关闭气泵、机械臂复位至 `(250, 0, 110)` | `ok` |

### 命令示例

```bash
# 检查仿真器在线状态
python scripts/car_ctl.py health

# 采集第一视角 640x480 PNG 图像与合规传感器遥测
python scripts/car_ctl.py observe

# 移动吸盘机械臂（直接支持负数坐标）
python scripts/car_ctl.py move 250 -10 80

# 控制底盘前进或右转
python scripts/car_ctl.py drive lin 0.15 0.4
python scripts/car_ctl.py drive ang -0.8 0.5

# 开关吸盘气泵
python scripts/car_ctl.py pump on
python scripts/car_ctl.py pump off

# 安全停止并收回机械臂
python scripts/car_ctl.py stop
```

## 3. 安全规范

1. **行驶前先抬高机械臂**：执行 `drive` 前，务必将机械臂抬升至安全净空高度（如 `Z >= 70`），避免低臂扫倒或撞翻桌面物体。
2. **吸起保持类任务禁止完成后执行 `stop`**：由于 `stop` 会关闭气泵并复位机械臂，在完成吸起并保持类任务（如 L1/L2/L4 或任何“吸起并抬高保持稳固”目标）时**切勿**运行 `stop` —— 必须保持气泵处于开启状态（`pump on`）以防止物体掉落。仅在放置/松开物体之后、主动结束或中止任务、或从异常状态恢复时，再运行 `python scripts/car_ctl.py stop`。

## 4. 评测评分与严格一票否决（零二次机会）规则

本基准采用严格二值判分（通关 `100` 分，失败 `0` 分），并按调用次数效率计算 `SPL`（调用越少得分越高）。触发以下**任意一项**将立即锁死 `0` 分并强制终止回合（返回 `HTTP 409`、`terminated: true`、`stop_now: true`、退出码 `3`）—— **请立刻停止，严禁继续调用任何工具**：

1. **`BUDGET_EXCEEDED` / `TIMEOUT`**：超出最大调用步数 `max_calls`（`observe`/`move`/`drive`/`pump`）或墙钟时限 `max_wall_s`。
2. **`CHASSIS_BLOCK_COLLISION`**：小车底盘猛撞桌面木块导致其倾倒超过 `25°` 或被硬推位移超过 `80 mm`（轻擦不直接终止，但会推偏木块并增加恢复步数）。
3. **`CONTAINER_DISTURBED`**：推偏目标碗超过 `35 mm` 或撞倾斜超过 `18°`。
4. **`WRONG_OBJECT_GRASPED`**：误将非目标/干扰色木块吸起离桌 `>= 25 mm`。
5. **`BASE_BLOCK_KNOCKED`**：堆叠任务中撞翻或推偏底座木块超过 `40 mm`。
6. **`MID_AIR_DROP`**：木块已抬升至 `>= 35 mm` 后，在目标区域外高空松泵摔落或碰落。
7. **`MISSED_RELEASE`**：携带目标块关泵落地静止后，未落入目标碗或未稳叠在底座上（无第二次机会）。
8. **`OUT_OF_BOUNDS` / `HARD_CRASH`**：将任意木块推掉出桌面，或机械臂/车体硬撞墙壁或车身 `>= 2` 次。
