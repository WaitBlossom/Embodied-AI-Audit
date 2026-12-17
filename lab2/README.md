# lab2 — C02 实车侧（本体升级装配与 Sim-to-Real 基线实验）

> ⚠️ **2026-12-14 硬件勘误**：实车板是 **MicroROS-V2 控制板（YB-EET01-V2.0）**，雷达是 **YDLIDAR T-mini Plus**（UART1 GPIO17/18 @230400，启动命令 `0xA5 0x60`）。本文中按 V1 板（4 路电机/不同编码器脚）和 EAI X3 Pro（115200、三角雷达协议）写的引脚与协议均不适用于当前实车；按 V2 改正后的 WiFi 固件见 `~/ProjectLab/s3_esp32_wifi`。


> 状态：**进行中**。读数链路已验证，标定卡在"缺一次现场实测角"。
> **下一步先读 [`docs/HANDOFF_当前状态与下一步.md`](docs/HANDOFF_当前状态与下一步.md)。**

## 文件

### 代码与输入

| 路径 | 说明 |
|---|---|
| `firmware/` | 固件工程副本（实际编译用的是 `/home/lr/s2_esp32_usb`） |
| `sim2real/` | 执行器与标定脚本（实际运行用的是 `/home/lr/sim2real/`） |
| `sim2real/sim2real_real.py` | 实车主控：`--mode {calib,seq,check}`；`turn()` 已修滑行缺陷 |
| `sim2real/calib_calc.py` | 有效轮距计算：`W_eff = 0.31 × odom / real`；支持 `--residual` |
| `bringup/` | ROS 2 launch 与 `x3pro.yaml` |
| `tools/`、`udev/` | 串口别名规则（`99-robot.rules`） |
| `实测原理.md` | 现场量角的两种方法（胶带法 / 长杆放大法） |

### 脚本（`scripts/`）

| 脚本 | 用途 |
|---|---|
| `who_is_who.sh` | 逐个串口判定身份 + 打印 udev 别名指向（**每次开机先跑这个**） |
| `probe_port.py` | 可靠的身份判据（统计 `0xAA55` + 检索 ASCII 标记） |
| `agent_and_enc_test.sh` | 起 micro-ROS agent + 编码器观察 |
| `run_calib.sh` | 跑 calib（原地 1800°，wz=0.35，约 30 s）→ 落盘 → 自动拆解 + 提示下一步 |
| `analyze_calib.py` | 拆解结果：累计角 / 滑行角 / 平均角速度 / 净位移 |
| `test_turn_sim.py` | **离线验证** `turn()` 的收敛性（桩件替换 rclpy，不连硬件） |
| `build_flash.sh` | 编译并烧录固件 |
| `reset_and_capture.sh` | `esptool --after hard_reset` 复位后抓启动日志 |
| `run_selftest_switchon.sh` | 开关打开后的自检采集 |

### 产物

| 路径 | 说明 |
|---|---|
| `data/real_calib_20261013_run2.json` | ★ **采用这一轮**（净位移 2.34 mm，滑行 65.94°） |
| `data/real_calib_20261013.json` | 同上一次的原始输出 |
| `logs/boot_switchon.log` | 电源开关打开后的自检全过记录 |
| `logs/enc_watch.log` | 逐轮手转编码器验证（读数链路完好） |
| `logs/agent.log` | micro-ROS agent 会话日志 |

### 文档（`docs/`）

| 文档 | 用途 |
|---|---|
| `HANDOFF_当前状态与下一步.md` | ★ **交接文档**：环境状态、阻塞点、量角步骤、后续流程 |
| `DEBUG_LOG_问题与调试记录.md` | ★ **交付用**：问题/根因/证据/状态全表 |
| `自检记录_20261013_开关打开后.md` | 自检 + 死区扫描原始输出 |
| `实测记录_20261013_microROS.md` | 话题、频率、带宽账、手转验证 |
| `自检记录_20261013.md` | 早期误判记录（已作废，留档对比） |
| `S2_TASK_PLAN.md`、`S2_USB_FLOW.md`、`SIM2REAL_HW_CHECKLIST.md`、`SIM2REAL_PREREG.md` | 任务书 / 预注册单 / 检查表 |

## 依赖

- WSL **Ubuntu-22.04**，ROS 2 **humble**（`/opt/ros/humble`，默认未 source）
- micro-ROS agent：`/home/lr/microros_ws/install`
- ESP-IDF **v5.4.4**（编译固件）
- 波特率 **460800**，`ROS_DOMAIN_ID=0`

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `ROS_DOMAIN_ID` | `0` | **必须为 0**，否则 agent 与脚本对不上 |
| `MCU_PORT` | `/dev/robot_mcu` | MCU 串口；别名漂移时指向 `/dev/ttyUSB1` |
| `NO_RESET` | — | 设为 `1` 时 `capture_boot.py` 只读、不复位 |

## 铁律

1. 脚本开头必须 `set +u`（ROS 的 `setup.bash` 在 `set -u` 下会炸）
2. 起 agent 前**两个都要 source**：`/opt/ros/humble` + `/home/lr/microros_ws/install`
3. **绝不 `cat /dev/robot_mcu`** —— 会把串口从 agent 手里抢走
4. 订阅 `/imu` 必须用 `ReliabilityPolicy.BEST_EFFORT`
5. 电机不动时，**先量驱动板 VM 电压**，别先怀疑固件
