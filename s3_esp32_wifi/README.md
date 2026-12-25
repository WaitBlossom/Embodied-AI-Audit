# s3_esp32_wifi — MicroROS-V2 控制板 WiFi micro-ROS 固件

本工程是实车（lab2 同款**四电机**底盘）的 WiFi micro-ROS 固件，基于 lab2 的
`s2_esp32_usb` 改写：去掉 UART 串口传输，改为 **WiFi STA + UDP micro-ROS**；
雷达驱动按实机 **YDLIDAR X3 Pro**（115200 8N1，上电连续输出）解析；
电机/编码器引脚、正反转极性、右侧编码器 A/B 对调、10ms 轮速闭环 PID 全部参考 **S1 RacingTask** 源码。

> ⚠️ 2026-12-25 更正：实车是 **4 电机**（不是 2 电机）。此前按 V2 文档只驱动 M1/M3 两个电机，
> 导致前轮两个轮子反向转、车打转不直行。恢复为 lab2/RacingTask 的四电机 + 轮速闭环。

## 硬件对应（四电机，对齐 RacingTask / lab2）

| 功能 | GPIO / 参数 |
|---|---|
| M1 左前 | A=GPIO4，B=GPIO5（正转=B，PWM） |
| M2 左后 | A=GPIO15，B=GPIO16（正转=B，PWM） |
| M3 右前 | A=GPIO9，B=GPIO10（正转=A，PWM） |
| M4 右后 | A=GPIO13，B=GPIO14（正转=A，PWM） |
| 编码器 H1 左前 | A=GPIO6，B=GPIO7 |
| 编码器 H2 左后 | A=GPIO47，B=GPIO48 |
| 编码器 H3 右前 | A=GPIO11，B=GPIO12（A/B 对调，同 RacingTask encoder.c） |
| 编码器 H4 右后 | A=GPIO1，B=GPIO2（A/B 对调） |
| 状态灯/蜂鸣器 | LED1=GPIO45/48 等（RGB 灯）；蜂鸣器 GPIO47；电池检测 GPIO3 |
| 雷达 X3 Pro | UART1 只开 RX：GPIO18 ← 雷达 Tx，**115200** 8N1（UART1_TX 不占引脚，无启动命令） |
| 雷达电机 M_CTR | GPIO17（原 UART1_TX）**MCPWM** 10kHz PWM 调速（`LIDAR_MCTR_DUTY_PCT=12` ≈ 6.2Hz；LEDC 8 通道全给四电机）。2026-12-25 降速：默认恒高 ~9.9Hz 抖动大 → 12% 约 6.2Hz；`/scan` 改 20ms 轮询新帧（原 100ms 与雷达帧率拍频，std 0.053s→0.023s） |
| 图传模块接口 | UART2：TX=GPIO36，RX=GPIO35（本固件未用） |
| 调试/烧录串口 | UART0 GPIO43/44（Type-C，115200 日志） |

## 电机控制（参考 RacingTask motor.c / pwm_motor.h）

- LEDC LOW_SPEED 25kHz 10bit，CH0..7 → M1/M2/M3/M4 各两路；forward = 正转脚 PWM、反转脚 0；coast = 两脚 0。
- **10ms 轮速闭环**（`motor_control_task`，核心1/优先级10）：增量式 PID kp=1.0 ki=0.2 kd=0.2；
  `/cmd_vel.linear.x` 直接是 m/s 目标（`MOTOR_MAX_SPEED=1.0`），差速逆解 `v_l=vx-wz*L/2, v_r=vx+wz*L/2`。
- 死区：PID 输出 ±200 后叠加 200 ticks 再限幅 ±400（RacingTask `PWM_MOTOR_DEAD_ZONE`），
  换算 10bit LEDC = 512/1023（50% 满量程）。
- 里程计在 10ms 任务里用四路编码器增量积分（左=(M1+M2)/2，右=(M3+M4)/2），50Hz timer 只负责发布。

## 通信配置

- WiFi：`Cool_Li` / 真实密码写在本地 `sdkconfig`（仓库里脱敏为 `***`；构建前必须确认本地 `sdkconfig` 已填回，否则会关联成功后 4-way handshake 超时 `run -> init (0xf00)` 反复重连）
- micro-ROS agent：`10.197.238.59:9999`（`CONFIG_MICRO_ROS_AGENT_IP/PORT`），`rcl_init_options_set_domain_id(..., 20)`
- 话题：`/odom`（50Hz）、`/imu`（best_effort，占位，未接 QMI8658B 驱动）、
  `/scan`（10Hz，`laser_frame`，361 点，[-π, π]）、订阅 `/cmd_vel`
- 节点名：`/s3_esp32`
- libmicroros.a 需按 `RMW_UXRCE_MAX_PUBLISHERS=3`（/odom /imu /scan）、
  `RMW_UXRCE_TRANSPORT=udp`、**`UCLIENT_UDP_TRANSPORT_MTU=1400`、`UCLIENT_MIN_HEARTBEAT_TIME_INTERVAL=10`、
  `RMW_UXRCE_STREAM_HISTORY=8`** 构建；`components/micro_ros_espidf_component/colcon.meta` 已改。
  原 512B MTU + 1ms 心跳让可靠流发布被 ACK 拖到 ~4Hz 并产生 ~700 包/s 心跳风暴（见
  `D:\ClaudeCode\projects\ProLab\话题频率排查报告_20261220.md`）。重建时注意顶层 `include/` 目录
  要与 `micro_ros_src/install/include` 同步后再编 rmw 包，否则结构体布局不一致直接 panic。
- `/odom`、`/scan` 仍是 RELIABLE QoS，但 `rmw_uros_set_publisher_session_timeout(pub, 3)` 改成非阻塞
  （ACK 在后台重传确认；缓冲满时丢本帧）。`/scan` 不发 `intensities`（原先是 361 个 0，白占 1.4KB）。
- 断线看门狗：每 1s `rmw_uros_ping_agent(200, 1)`，连续 10 次失败才重连（热点 WiFi RTT 抖动 8~116ms，
  30ms 超时会在 50Hz timer 下约 10s 误判掉线）。

## 编译 / 烧录

```bash
source ~/esp/esp-idf/export.sh
cd ~/ProjectLab/s3_esp32_wifi
idf.py build
# 烧录（UART0 / Type-C，Windows esptool 或 WSL idf.py -p /dev/ttyUSB0 flash）
idf.py -p PORT flash
```

产物：`build/s3_esp32_wifi.bin`（app，0x10000）、`build/bootloader/bootloader.bin`（0x0）、
`build/partition_table/partition-table.bin`（0x8000）。D 盘 `firmware/` 下有对应副本。

## 已知限制

- 轮距 **0.2987 m**（2026-12-25 第2轮 rotation 2.560/2.443=1.0477 × 轮周长修正 0.9899；RacingTask 图纸值 0.31）、
  轮周长 **196.1 mm**（两轮 `calib_v2.py distance` 标定：204.2×0.9701=198.1 → ×0.9899=196.1；RacingTask 原值 204.2）、
  1040 脉冲/圈 同 RacingTask；如需精调按 `realcar/calib` 复测回填。
- IMU 仅为里程计占位；未做 QMI8658B 驱动；`/imu` 的 linear_acceleration.x/y、angular_velocity.x/y
  借壳发布四路编码器增量（诊断用，同 lab2）。
- 本固件不做电池电压检查（USB 供电可跑 WiFi/传感器），但驱动电机需要 12V 电池。
- 雷达扫描索引按 V2 文档 `+180°` 重映射；实际安装朝向需在 rviz2 里核对。
- 实测话题频率（热点 WiFi + Windows UDP 中转）：`/odom` 36–49 Hz（hz 48.8–49.9）、`/imu` 42–50 Hz
  （best_effort 偶有丢包）、`/scan` 5.7–7.7 Hz（受雷达转速限制，不是 timer 10Hz）；随热点 RTT 抖动有窗口波动。
  WiFi 已设 `WIFI_PS_NONE`。

## 与官方 V2 固件的关系

亚博官方 V2 固件（`MicroROS-V2-v1.1.0-complete.bin`，烧 0x0）是当前板子上烧的固件，
需要 12V 电池（>6.5V）才初始化；通过串口协议用 `config_robot.py`（D 盘 `scripts/config_v2_board.py`）
配置 WiFi/agent/domain。若想用自制固件，可保留本工程并在需要时重烧。
