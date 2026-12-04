---
name: ros2-car-pick
description: ROS2 吸盘机械臂小车仿真器的最小跨平台控制技能（提供观测、移动机械臂、底盘行驶、气泵开关与急停等原子指令）。
---

# 吸盘机械臂小车控制（最小基准测试技能）

本技能仅为 ROS2 吸盘机械臂小车仿真器（`ros2car_sim`）提供底层观测与执行原语。所有视觉感知、状态估计、路径规划与结果验证均由你直接根据相机图像和传感器输出自主完成。

## 1. 机器人物理特性与坐标系参考

- **相机**：前置俯视相机（向下倾斜约 30°），输出 `640×480` 第一视角 RGB 图像（`PNG`）。
- **开环舵机机械臂**（`move <x> <y> <z>`）：
  - `+X`：前向，有效范围 `150` 至 `300`（正前方工作区最佳位置约为 `X ≈ 250, Y ≈ 0`）。
  - `+Y`：左向，有效范围 `-40` 至 `40`。
  - `+Z`：向上，有效范围 `0` 至 `140`（每单位约 `1.6 mm`）。
  - 机械臂采用开环位置舵机控制，对桌面物体**无触觉或力传感器**（`arm_xyz` 返回指令目标坐标）。下压过深可能推开或撞翻木块，导致无法形成有效吸附。
- **底盘运动**（`drive <lin|ang|arc> ...`）：
  - `lin > 0` 前进，`lin < 0` 后退（`|lin| <= 0.25` m/s）。
  - `ang > 0` 左转（逆时针），`ang < 0` 右转（顺时针）（`|ang| <= 1.2` rad/s）。
  - 单次脉冲持续时间 `dur` 必须在 `0.05` 至 `1.5` 秒之间。
- **无真空吸附传感器**：
  - 吸盘**没有真空度或接触密封传感器**。
  - `pump on` 和 `pump off` 仅控制气泵开关，绝不会返回是否已吸住物体。
  - 若需确认木块是否已被稳固吸起或释放，请抬升或调整位置后调用 `observe` 并直接查看保存的图像。
- **仿真器地址与回合终止**：
  - 默认读取环境变量 `ROS2CAR_SIM_URL`（未设置时回退为 `http://127.0.0.1:8765`），任意子命令均可通过 `--url <URL>` 覆盖。
  - 基准回合严格限制总调用次数与墙钟时间，并执行一票否决规则。若任意指令返回 HTTP `409`（`terminated: true`、退出码 `3`，含 `failed_reason`），**请立即停止**并汇报终止原因。

## 2. 原子命令接口

在本技能目录下使用 `python`（或 `python3`）运行（仅依赖 Python 3.9+ 标准库，在 Windows、macOS 和 Linux 上行为一致）：

| 命令 | 参数与合法范围 | 返回字段（JSON） |
| :--- | :--- | :--- |
| `health` | *（无参数）* | `ok`, `online`, `url` |
| `observe` | `[--out PATH]`（默认 `./sim_frames/obs_<seq>.png`） | `image_path`, `arm_xyz`, `pump_on`, `ultrasonic_m`, `sim_time_s`, `action_count`, `total_calls`, `max_calls`, `remaining_calls`, `stalled` |
| `move` | `<x> <y> <z>`（`X∈[150,300], Y∈[-40,40], Z∈[0,140]`） | `ok`, `arrived`, `stalled`, `arm_xyz`, `total_calls`, `max_calls`, `remaining_calls` |
| `drive` | `lin\|ang <val> <dur>` 或 `arc <lin> <ang> <dur>` | `ok`, `mode`, `vx`, `wz`, `dur`, `total_calls`, `max_calls`, `remaining_calls` |
| `pump` | `on` 或 `off` | `ok`, `pump_on`, `total_calls`, `max_calls`, `remaining_calls` |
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
