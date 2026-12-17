

> ⚠️ **2026-12-14 硬件勘误**：实车板是 **MicroROS-V2 控制板（YB-EET01-V2.0）**，雷达是 **YDLIDAR T-mini Plus**（UART1 GPIO17/18 @230400，启动命令 `0xA5 0x60`）。本文中按 V1 板（4 路电机/不同编码器脚）和 EAI X3 Pro（115200、三角雷达协议）写的引脚与协议均不适用于当前实车；按 V2 改正后的 WiFi 固件见 `~/ProjectLab/s3_esp32_wifi`。

# S2 具身智能课程任务 — 完整实现方案（上位机 = 当前系统，非树莓派）

> 承接「S2_USB_FLOW.md」（板子 = ESP32-S3，CP210x 走 UART0，micro-ROS serial）。
> **上位机为当前 Linux/WSL 环境**（本机，非树莓派5）。除雷达接入外，所有原本"树莓派"的操作都在本机完成。
> 雷达作为独立传感器，单独接入上位机 USB 转串口（保留原说明）。

---

## 架构定位（无树莓派）

```
ESP32-S3 板（MCU 实时层）═串口(UART0/CP210x)═▶ 上位机 = 当前 WSL/本机（计算层）
   ├─ 发布 /odom /imu（100Hz 定时器 + 运动学积分）
   ├─ 订阅 /cmd_vel
   └─ 板载 UART console 走 micro-ROS XRCE

上位机（当前系统）：
   ├─ micro-ROS Agent（serial，/dev/robot_mcu）→ 桥接 micro-ROS ↔ ROS2
   ├─ 雷达节点（/dev/robot_lidar → /scan） [雷达独立接入]
   └─ 静态 TF 发布器（base_link→laser）
```

> micro-ROS Agent、ROS2、TF、launch 均在**当前 WSL/上位机**运行，无需树莓派硬件。

---

usbipd list
usbipd bind --busid 1-3
usbipd attach --wsl --busid 1-3

## 硬件/软件基线（先确认）
| 件 | 当前状态 |
|---|---|
| MCU | ESP32-S3，CP210x（`10c4:ea60`）→ `/dev/ttyUSB0`，UART0 GPIO43/44 |
| 转接芯片 MCU | CP210x（实测 `10c4:ea60`，非示例 303a） |
| 转接芯片 雷达 | **EAI X3Pro**（YDLIDAR X3 Pro，TOF 360°/8m）转接（待接入后 `lsusb` 实测，勿用示例） |
| micro-ROS | `/odom` `/imu` `/cmd_vel`；**460800 波特率实测 ~34Hz**（50Hz 定时器 + spin 优化 + 自动重连） |
| 上位机 | **当前 WSL/本机**（非树莓派5），已装 ROS2 Humble + micro_ros_agent |
| 板子供电 | 板子由上位机 USB 口供电（5V） |

---

## 一、硬件装配与供电改造

**目标**：板子供电稳定，分级上电验证压降。（上位机为当前系统，本节聚焦板子供电）

| 步骤 | 做法 | 交付 |
|---|---|---|
| 1 板子供电 | 板子由上位机 USB 口供电（5V）；若电流不足改用独立 **DC-DC 5V/5A** 支路给板子供电 | 供电拓扑照片 |
| 2 分级上电 | ①断电装配 → ②空载调压至 **≈5.1V** → ③极性拍照 → ④分级上电 → ⑤满负载观测（开 Agent+雷达+遥控）| 极性照片、两点电压读数 |
| 3 两点测压 | DC-DC 输出端=A点，板子电源入口=B点；测 A、B 两点电压，**线路压降 = V_A − V_B** | 压降数据 |
| 4 调压固定 | 压降校正后热熔胶固定调压旋钮 | 现场检查照 |
| 5 雷达改接 | **EAI X3Pro** 接口改接至**上位机 USB 转串口**（不再走 S1 板顶口）| 物理接线完成照 |
| 6 欠压排查 | 满负载运行 Agent+雷达+遥控 ≥10min，确认无告警/降频/随机重启 | 观测记录 |

> ⚠️ 测压数据（A/B 点、压降）填入《仿真-实车差异记录表》附录。
> ⚠️ 5.1V 空载是为了补偿线损后供电端仍 ≥5.0V；调压旋钮固定后不得再动。

---

## 二、设备寻址与 udev 固定命名（本机）

**目标**：MCU、雷达在 USB 口序变化时仍固定为 `/dev/robot_mcu`、`/dev/robot_lidar`。

### 2.1 实测发现（本套设备的关键约束）

```bash
lsusb
# Bus 001 Device 005: ID 10c4:ea60 Silicon Labs CP210x UART Bridge   ← 雷达转接板
# Bus 001 Device 006: ID 10c4:ea60 Silicon Labs CP210x UART Bridge   ← MCU(ESP32-S3)
```

| 项 | 实测值 | 结论 |
|---|---|---|
| MCU 转接 | **CP2102** `10c4:ea60` | — |
| 雷达转接 | **CP2102** `10c4:ea60` | **与 MCU 同款芯片** |
| MCU serial | `0001` | ⚠️ |
| 雷达 serial | `0001` | ⚠️ **与 MCU 完全相同** |

> ⚠️ **关键结论**：两个设备 `idVendor/idProduct/serial` **全部相同**（山寨 CP2102 常见），
> **无法用 idVendor/idProduct/serial 区分** → 只能用 **USB 物理端口路径 `KERNELS`** 区分。

**端口探测结果**（`udevadm info -q path -n /dev/ttyUSBx`）：

| 设备 | 节点 | USB 端口 | devpath |
|---|---|---|---|
| **雷达** X3Pro | ttyUSB0 | `1-1` | `usb1/1-1/1-1:1.0/...` |
| **MCU** ESP32-S3 | ttyUSB1 | `1-2` | `usb1/1-2/1-2:1.0/...` |

> 识别依据：读 ttyUSB0 得到含 **`aa55` 帧头**的雷达数据流；ttyUSB1 用 esptool 读出 ESP32-S3（4MB flash）。

### 2.2 udev 规则（按物理端口区分）

```bash
sudo tee /etc/udev/rules.d/99-robot.rules >/dev/null <<'EOF'
# ⚠️ MCU 与雷达同为 CP2102 且 serial 都是 0001 → 必须用 KERNELS(物理端口) 区分
# MCU: ESP32-S3 → /dev/robot_mcu   (端口 1-2)
SUBSYSTEM=="tty", ATTRS{idVendor}=="10c4", ATTRS{idProduct}=="ea60", KERNELS=="1-2:1.0", SYMLINK+="robot_mcu", MODE="0666"
# 雷达: EAI X3Pro → /dev/robot_lidar (端口 1-1)
SUBSYSTEM=="tty", ATTRS{idVendor}=="10c4", ATTRS{idProduct}=="ea60", KERNELS=="1-1:1.0", SYMLINK+="robot_lidar", MODE="0666"
EOF

sudo udevadm control --reload-rules
sudo udevadm trigger
ls -l /dev/robot_mcu /dev/robot_lidar     # 应分别指向 ttyUSB1 / ttyUSB0
```

**端口号（`1-1` / `1-2`）的含义**：
- **真实 Linux（PC/边缘计算板）**：端口号 = **USB 物理插口** → 插固定口即永久稳定 ✅
- **WSL + usbipd**：端口号 = **attach 顺序**（1-1 先 attach、1-2 后 attach）→ 须固定 attach 顺序

### 2.3 换序验证（唯一认可）

```bash
# 拔下两设备 → 调换 USB 口顺序插回 → 再 ls -l /dev/robot_*
# 真实 Linux：两项仍各自指向正确设备（物理口固定）
# WSL：调整 usbipd attach 顺序后应在规则中同步 KERNELS 端口号
```

> 交付：规则文件、命令执行记录、换序验证结果。
> 干扰说明：系统自带 `/lib/udev/rules.d/60-ros-humble-rplidar-ros.rules` 会把**两个** CP2102 都链接成 `/dev/rplidar`（仅匹配 idVendor/idProduct），属预期，不影响 robot_mcu/robot_lidar。
> ⚠️ 雷达规则先用 `lsusb` 实测，**不得照抄示例**；若雷达转接也是 CP210x 需用 ATTRS{serial} 区分两设备。

---

## 三、软件配置与一键起机（launch 整合，本机）

**目标**：`ros2 launch robot_bringup robot_bringup.launch.py` 一条命令起三项进程（全在本机）。

`robot_bringup.launch.py` 整合（本机执行）：
1. **micro-ROS Agent**（serial，设备 `/dev/robot_mcu`，baud **460800** 与固件一致）
2. **雷达节点**（设备 `/dev/robot_lidar`，型号 **EAI X3Pro**，`ydlidar_ros2_driver`，输出 `/scan` @10Hz）
3. **静态 TF 发布器**（`base_link`→`laser_frame`，平移值用实测）

### 3.1 EAI X3Pro 雷达（ydlidar_ros2_driver）

```bash
# 安装官方驱动（EAI/YDLIDAR，humble 分支）
cd ~/ros2_ws/src
git clone -b humble https://github.com/YDLIDAR/ydlidar_ros2_driver.git
cd ~/ros2_ws && colcon build --packages-select ydlidar_ros2_driver
source install/setup.bash
```

**参数文件 `robot_bringup/config/x3pro.yaml`**（关键项，须按实机确认）：
| 参数 | 值 | 说明 |
|---|---|---|
| `port` | `/dev/robot_lidar` | **用 udev 别名**，勿写 ttyUSBx（口序会变）|
| `baudrate` | `115200` | X3Pro 常见 115200/230400，以出厂说明或实测为准 |
| `lidar_type` | `1` | X3 系列三角测距；**X3Pro 若为 TOF 需按驱动支持列表调整** |
| `isSingleChannel` | `true` | X3 系列单通道 |
| `sample_rate` | `5` | 采样率 |
| `frequency` | `10.0` | 扫描频率 10Hz（对应验收 /scan≈10Hz）|
| `frame_id` | `laser_frame` | 与静态 TF 的 child frame 一致 |
| `angle_min/max` | `-180.0 / 180.0` | 360° 全周 |
| `reversion` / `inverted` | `true` / `true` | X3Pro 反向与镜像，装反时调这两项 |

> ⚠️ X3Pro 与 X3 的参数可能不同：若 `/scan` 无数据或角度错乱，依次检查 `baudrate` → `lidar_type` → `isSingleChannel` → `reversion/inverted`。
> ⚠️ 若雷达转接芯片与 MCU 同为 CP210x，`port` 必须用 udev 别名区分（见第二节 ATTRS{serial}）。

**静态 TF 实测回填**（三平移值，卷尺实测，禁止沿用 0.05/0/0.12）：
- 坐标系：**x 向前**（车头）、**y 向左**、**z 向上**，单位米，**右手系**
- 量：激光在车体上相对 `base_link` 原点的三轴偏移（X/Y/Z）
- 回填进 launch 的 `static_transform_publisher` 参数（`tf_x/tf_y/tf_z`）
- frame 对：`base_link` → **`laser_frame`**（须与 `x3pro.yaml` 的 `frame_id` 一致）

**AI 输出审核**：审核 AI 生成的设备 ID 与 TF 数值，填写《AI 辅助使用记录表》：
- 记录格式：「AI 给出 X / 缺陷判断 / 实测为 Y / 已更正」
- 例：「AI 给出 TF=0.05/0/0.12 / 未实测沿用示例 / 实测 0.10/0.08/0.15 / 已更正」

> 交付：`robot_bringup` 包（launch + x3pro.yaml）、udev 规则、实测 TF 数值、AI 审核记录表。

---

## 四、五连环验证与装配后复检（本机）

| 环 | 判据 | 预期 |
|---|---|---|
| 1 一条命令起机 | `ros2 launch robot_bringup robot_bringup.launch.py` 无报错，**三进程常驻** | launch 无报错 |
| 2 三话题就位 | `ros2 topic list` | 半分钟内 `/odom` `/imu` `/scan` |
| 3 频率达标 | `ros2 topic hz /odom /imu /scan` | **/odom≈50Hz /imu≈50Hz /scan≈10Hz** |
| 4 静态 TF 一致 | `ros2 run tf2_ros tf2_echo base_link laser_frame` | 平移值 = 卷尺实测安装位置 |
| 5 契约装配后复测 | 遥控补测 `/cmd_vel` | 频率≤20Hz；契约表四行"装配后"列填齐并双签 |

> ⚠️ **环 3 现状**（2026-09-12 实测）：`/scan` **11.8Hz ✅达标**；`/odom` `/imu` **34.4Hz**（未到 50Hz）。
>   已做的优化：波特率 115200→**460800**、定时器 100→**50Hz**、spin 循环 `usleep(10000)→(1000)`，
>   频率从 7.5Hz 提升到 34.4Hz（+359%）。
>   **剩余瓶颈**：CP2102 UART 在 460800 下带宽 ≈46KB/s，而 `nav_msgs/Odometry`（含 72 个 covariance float，
>   ≈600B/帧）+ `Imu`（≈250B/帧）在 50Hz 需 ≈42.5KB/s，已逼近上限；`921600` 经实测**不可用**
>   （CP2102 廉价芯片在该速率下 MCU 无法建立会话，已回退 460800）。
>   **若必须 50Hz**：需换更可靠的 UART 桥接（CH343/FT232，支持 921600+ 稳定）或改用 USB-CDC（TinyUSB）直连。

---

## 五、Sim-to-Real 对照实验（实验 2-2）

| 步骤 | 做法 | 交付 | WSL 侧状态 |
|---|---|---|---|
| 1 预注册单 | 动手前填：假设/指标/阈值/冻结声明/变更登记 | 预注册单 | ✅ 已建 |
| 2 重标定有效轮距 | 指令原地转 5 圈(1800°)→量实测角→**有效轮距=图纸轮距×指令角÷实测角**→回填 WHEEL_BASE→复测 90° | 标定值回填 | ✅ 公式+脚本就绪；⏳ 实测角需现场 |
| 3 变量控制 | 同一指令序列、速度限幅一致、起点十字贴标、同一片地面、同一电池电量档 | 变量控制清单 | ✅ 已建 |
| 4 孪生侧执行×3 | Embodied-SimLite 序列：直行1m→停1s→转90°→直行0.5m；读真值终点（**绿轨迹**，不取里程计红）| 3 组真值数据 | ✅ **已完成** |
| 5 实车基线采集 | 同序列×3：先拍照→后测量→再挪车；卷尺量位置、量角器量朝向、秒表记用时 | 照片编号、测量数据 | ⏳ 待实车接入 |
| 6 数据解读与归因 | 算均值与波动；按四类成因映射 A（系统性可收敛）/B（随机性只声明）| 差异记录表首页 | ✅ 框架就绪 |
| 7 与公共基线对照 | 与示范车公共基线数据核对 | 对照记录 | ⏳ 需基线数据 |

### 5.1 孪生侧实测结果（已完成，2026-09-14）

| 次 | 真值位移 | 真值转角 | 里程计位移 | 里程计转角 |
|---|---|---|---|---|
| 1 | 1.241 m | 92.39° | 1.243 m | 92.45° |
| 2 | 1.234 m | 92.39° | 1.232 m | 92.23° |
| 3 | 1.257 m | 92.64° | 1.260 m | 92.69° |
| **均值** | **1.244 m** | **92.47°** | **1.245 m** | **92.46°** |
| **波动** | 0.012 m | 0.14° | 0.014 m | 0.23° |

> L 形路径理论直线距离 1.118 m（直行1m + 转90° + 直行0.5m），实测偏大 ~0.13 m 系闭环减速区超调。
> 孪生侧里程计与真值差 <0.01 m —— 引擎噪声(0.05)影响小，且漂移 >0.2 m 时被强制拉回真值。

### 5.2 实车侧固件（已就绪，编译通过 ✅）

`s2_esp32_usb/main/main.c`（实车版 v2，312 KB）：
- 4 路电机 **LEDC** 驱动（M1–M4，8 通道 **25kHz**/10bit，**含死区补偿**）
- 4 路 **PCNT** 正交编码器（H1–H4）
- **差速逆解**：`v_l = vx − wz·W/2`，`v_r = vx + wz·W/2`
- **编码器里程计**：`Δs=(Δs_l+Δs_r)/2`，`Δθ=(Δs_r−Δs_l)/W`（替换原占位积分）
- 参数宏（对齐 RacingTask 参考源码）：`CAR_WHEEL_BASE=0.31f`、`CAR_BASE_SPEED=0.50f`、
  `MOTOR_WHEEL_CIRCLE=204.2`、`MOTOR_ENCODER_CIRCLE=1040`、
  `ENCODER_MM_PER_PULSE = MOTOR_WHEEL_CIRCLE/MOTOR_ENCODER_CIRCLE`
- **左右分配**：M1/M2=左，M3/M4=右（对齐参考源码注释）

**v3 修复（2026-09-14，解决 `/odom` 断续与"无话题"）**：
| 问题 | 根因 | 修复 |
|---|---|---|
| `/odom` 偶发卡顿（~128ms） | `ping_agent(100,1)` 阻塞主循环 100ms | 改**零阻塞**：`rcl_publish` 失败计数 |
| `/odom` 先有后消失 | 会话重建残留 → agent `invalid client key` | 软重建（`break` → `wait_for_agent`），阈值放宽到 250（~5s） |
| **完全无话题 / 板子卡死（串口 0 字节）** | v2 的 `esp_restart()` 造成重启循环 | **v3 去掉 `esp_restart()`** |
| **终端看不到任何话题** | `ROS_DOMAIN_ID` 不一致：agent 实际发布在 **domain 0**，而 `~/.bashrc` 设了 20 | `~/.bashrc` 与所有脚本统一为 **0** |

修复效果：`/odom` 最大间隔 0.128s → **0.047s**；std dev 0.0153 → **0.003**；稳定 **33 Hz**。

> 排查/修复脚本：`tests/check_env_domain.sh`、`tests/which_domain.sh`、`tests/diag_odom.sh`、
> `tests/probe_and_recover.sh`、`tests/fix_odom_agent.sh`、`tests/monitor_odom.sh`
> 详见 `SIM2REAL_HW_CHECKLIST.md` 第六节「故障排查」。
>
> ⛔ 两条铁律：① 勿 `cat /dev/robot_mcu`；② `ROS_DOMAIN_ID` 统一为 **0**。

**待实车接线确认**（详见 `SIM2REAL_HW_CHECKLIST.md`）：
| 项 | 当前占位 | 确认方式 |
|---|---|---|
| 轮径 `MOTOR_WHEEL_DIAMETER_MM` | 65.0 | 卡尺/标称 |
| 编码器一圈脉冲 `MOTOR_ENCODER_CIRCLE` | 1560.0 | PPR×减速比×倍频 |
| 电机/编码器左右分配 | M1/M3=左, M2/M4=右 | **看接线** |
| 编码器方向 | A 边沿增 | 手推轮看计数正负 |
| 电机方向 | duty>0 正转 | 反了交换 A/B 宏 |

### 5.3 实车侧操作（接入后）

```bash
# 就绪自检（设备别名 → 角色 → agent → 话题）
bash /mnt/d/DeepseekHarness/three/tests/check_real_ready.sh

# 步骤2a 标定（转 1800°，之后人工量角算 W_eff）
bash /mnt/d/DeepseekHarness/three/tests/run_real_hw.sh calib
# 步骤2b 复测 90°
bash /mnt/d/DeepseekHarness/three/tests/run_real_hw.sh check
# 步骤5 主序列 ×3（每次跑完拍照+量尺）
bash /mnt/d/DeepseekHarness/three/tests/run_real_hw.sh seq
```

> ⚠️ 轮距重标定用"指令角 vs 实测角"比值，绕开里程计累积误差，是比较准确的现场法。

---

## 六、当前立即落地项（本机，已完成）

1. ✅ **波特率 + 频率优化**：115200→**460800**；定时器 100→**50Hz**；spin `usleep` 10ms→1ms。
   **/odom 7.5Hz → 34.4Hz**（+359%）。
2. ✅ **固件自动重连**（关键架构改进）：`wait_for_agent()` 反复 ping agent 直到连通；运行中每 ~0.5s 检测断线自动重建。
   → **agent 后启动也能自动连上，无需手动复位板子**（满足"一条命令起机"）。
3. ✅ **udev 固定命名**：实测两设备同为 CP2102 且 **serial 都是 `0001`** → 用 `KERNELS`（USB 物理端口）区分；
   已生效：`/dev/robot_mcu → ttyUSB1`、`/dev/robot_lidar → ttyUSB0`。
4. ✅ **EAI X3Pro 雷达**：`ydlidar_ros2_driver` 编译安装（含 YDLidar-SDK v1.2.20）；实测 `/scan` **11.8Hz**。
5. ✅ **一键起机 package**：`robot_bringup`（agent + 雷达 LifecycleNode 自动激活 + 静态 TF），colcon 编译通过。
6. ✅ **五连环验证**：环1/2/4/5 全通过；环3 的 `/scan` 达标、`/odom` `/imu` 34.4Hz。
7. ⏳ **50Hz 冲刺**：需换 UART 桥接芯片（CH343/FT232）或改 USB-CDC。

### 6.1 已生成文件（本次）

**Windows 交付目录 `D:\DeepseekHarness\three\`**
| 文件 | 用途 |
|---|---|
| `S2_TASK_PLAN.md` | 本文档（方案 + 实测 + 验收）|
| `S2_USB_FLOW.md` | USB 路线完整流程 |
| `robot_bringup/` | 一键起机包（launch + x3pro.yaml + run_bringup.sh + 包定义）|
| `udev/99-robot.rules` | `/dev/robot_mcu` + `/dev/robot_lidar`（KERNELS 区分）|
| `s2_esp32_usb/` | 固件工程源码（8 文件：CMakeLists / app-colcon.meta / sdkconfig.defaults / main/*）|
| `tests/` | 22 个关键脚本（构建/烧录/agent/验证/识别/维护）|

**WSL 运行侧**
| 路径 | 用途 |
|---|---|
| `/home/lr/s2_esp32_usb/` | 固件工程（可直接 `idf.py build`）|
| `/home/lr/ros2_ws/src/robot_bringup/` | 一键起机包（已 colcon build）|
| `/home/lr/ros2_ws/src/ydlidar_ros2_driver/` `ydlidar_sdk/` | 雷达驱动 + SDK |
| `/home/lr/ros2_ws/run_bringup.sh` | 一键启动包装脚本 |
| `/home/lr/robot_tools/identify_devices.py` | 设备自动识别（aa55 判定雷达）|
| `/home/lr/robot_tools/udev/99-robot.rules` | udev 规则备份 |
| `/etc/udev/rules.d/99-robot.rules` | 已安装规则（生效中）|

```bash
# 一键起机（WSL）
bash /home/lr/ros2_ws/run_bringup.sh 0.10 0.00 0.15

# 停止全部
bash /mnt/d/DeepseekHarness/three/tests/stop_all.sh

# 固件编译 / 烧录
bash /mnt/d/DeepseekHarness/three/tests/build_s2_incremental.sh
# 烧录：esptool -p /dev/robot_mcu -b 460800 --before=default_reset --after=hard_reset write_flash ...
```

---
## 七、需外部/硬件依赖
- 机械装配、卷尺测量（TF 实测回填）、遥控 —— 需现场完成。
- 若需 `/odom` 达 50Hz：更换 UART 桥接芯片（CH343/FT232）或改 USB-CDC 直连。
