# s3_esp32_wifi — MicroROS-V2 控制板 WiFi micro-ROS 固件

本工程是 **MicroROS-V2 控制板（YB-EET01-V2.0）** 的自制固件，基于 lab2 的
`s2_esp32_usb` 改写：去掉 UART 串口传输，改为 **WiFi STA + UDP micro-ROS**；
雷达驱动按实机 **YDLIDAR X3 Pro**（115200 8N1，上电连续输出）解析；电机/编码器引脚按 **V2** 引脚表改正。

> ⚠️ 2026-12-14 硬件勘误：之前的 lab2 文档按 V1 板（4 路电机、不同编码器引脚）与
> EAI X3 Pro 雷达书写，与实车不符。本工程以 V2 文档（YahboomTechnology/MicroROS-V2-Robot-Car）为准。

## 硬件对应（V2）

| 功能 | GPIO / 参数 |
|---|---|
| 左电机 M1 | A=GPIO13，B=GPIO14 |
| 右电机 M2 | A=GPIO11，B=GPIO12 |
| 左编码器 H1 | A=GPIO5，B=GPIO4 |
| 右编码器 H2 | A=GPIO7，B=GPIO6 |
| 状态灯/蜂鸣器 | LED1=GPIO48，LED2=GPIO45，Buzzer=GPIO47 |
| 电池检测 | GPIO3 |
| 雷达 X3 Pro | UART1 只开 RX：GPIO18 ← 雷达 Tx，**115200** 8N1（UART1_TX 不占引脚，无启动命令） |
| 雷达电机 M_CTR | GPIO17（原 UART1_TX）LEDC PWM：TIMER_1 / CH_4，10kHz，37% ≈ 6Hz，0%=停转 |
| 图传模块接口 | UART2：TX=GPIO36，RX=GPIO35（本固件未用） |
| 调试/烧录串口 | UART0 GPIO43/44（Type-C，115200 日志） |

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

- `MOTOR_DUTY_MIN=613`、轮距 0.31 m、1040 脉冲/圈来自 **V1 的 310 电机**实测，V2 的 520 电机需重新实测回填。
- IMU 仅为里程计占位；未做 QMI8658B 驱动。
- 本固件不做电池电压检查（USB 供电可跑 WiFi/传感器），但驱动电机需要 12V 电池。
- 雷达扫描索引按 V2 文档 `+180°` 重映射；实际安装朝向需在 rviz2 里核对。
- 实测话题频率（热点 WiFi + Windows UDP 中转）：`/odom` 36–49 Hz（hz 48.8–49.9）、`/imu` 42–50 Hz
  （best_effort 偶有丢包）、`/scan` 5.7–7.7 Hz（受雷达转速限制，不是 timer 10Hz）；随热点 RTT 抖动有窗口波动。
  WiFi 已设 `WIFI_PS_NONE`。

## 与官方 V2 固件的关系

亚博官方 V2 固件（`MicroROS-V2-v1.1.0-complete.bin`，烧 0x0）是当前板子上烧的固件，
需要 12V 电池（>6.5V）才初始化；通过串口协议用 `config_robot.py`（D 盘 `scripts/config_v2_board.py`）
配置 WiFi/agent/domain。若想用自制固件，可保留本工程并在需要时重烧。
