# s3_esp32_wifi — MicroROS-V2 控制板 WiFi micro-ROS 固件

本工程是 **MicroROS-V2 控制板（YB-EET01-V2.0）** 的自制固件，基于 lab2 的
`s2_esp32_usb` 改写：去掉 UART 串口传输，改为 **WiFi STA + UDP micro-ROS**；
雷达驱动按实机 **YDLIDAR T-mini Plus** 重写；电机/编码器引脚按 **V2** 引脚表改正。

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
| 雷达 T-mini Plus | UART1：TX=GPIO17 → 雷达 RX，RX=GPIO18 ← 雷达 TX，**230400** 8N1，启动命令 `{0xA5,0x60}` |
| 图传模块接口 | UART2：TX=GPIO36，RX=GPIO35（本固件未用） |
| 调试/烧录串口 | UART0 GPIO43/44（Type-C，115200 日志） |

## 通信配置

- WiFi：`Cool_Li` / `123456li`（写在 `sdkconfig`）
- micro-ROS agent：`10.197.238.59:9999`（`CONFIG_MICRO_ROS_AGENT_IP/PORT`），`rcl_init_options_set_domain_id(..., 20)`
- 话题：`/odom`（50Hz）、`/imu`（best_effort，占位，未接 QMI8658B 驱动）、
  `/scan`（10Hz，`laser_frame`，361 点，[-π, π]）、订阅 `/cmd_vel`
- 节点名：`/s3_esp32`
- libmicroros.a 需按 `RMW_UXRCE_MAX_PUBLISHERS=3`（/odom /imu /scan）与
  `RMW_UXRCE_TRANSPORT=udp` 构建；`components/micro_ros_espidf_component/colcon.meta` 已改。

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

## 与官方 V2 固件的关系

亚博官方 V2 固件（`MicroROS-V2-v1.1.0-complete.bin`，烧 0x0）是当前板子上烧的固件，
需要 12V 电池（>6.5V）才初始化；通过串口协议用 `config_robot.py`（D 盘 `scripts/config_v2_board.py`）
配置 WiFi/agent/domain。若想用自制固件，可保留本工程并在需要时重烧。
