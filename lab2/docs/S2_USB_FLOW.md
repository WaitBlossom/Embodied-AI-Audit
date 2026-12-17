# S2 实体板 micro-ROS — USB 串口路线（完整流程与实测）

> 换新 ESP32-S3（4MB Flash）后改走 **USB 接口**（弃 WiFi/UDP）。
> 通过 **CP210x USB-TTL 小板**接 ESP32-S3 的 **UART0**，micro-ROS 走 **serial 传输**。
> 相对 WiFi 路线：烧录免按键（自动复位）、无 usbipd 掉线、无中继/domain 问题。

---

## 1. 环境速查

| 项 | 值 |
|---|---|
| WSL | Ubuntu-22.04，用户 `lr` |
| 工程目录 | WSL `/home/lr/s2_esp32_usb/` ｜ Windows `s2_esp32_usb/` |
| 板子 | **ESP32-S3**（4MB Flash，GD 芯片；原跑 TRACK_RACE 循迹固件，已覆盖） |
| 串口板 | **CP210x USB-to-UART**（Windows COM7 → WSL `/dev/ttyUSB0`） |
| 接线 | CP210x TX/RX → ESP32-S3 **UART0**（GPIO43 TX / GPIO44 RX），115200 8N1 |
| ESP-IDF | v5.4.4；ROS2 Humble；Agent 二进制 `/home/lr/microros_ws/install/.../micro_ros_agent` |
| 传输 | micro-ROS **custom transport（UART serial）**，`RMW_UXRCE_TRANSPORT=custom` |
| 节点 | `/s2_esp32` → 发布 `/odom` `/imu`（100Hz 定时器 + 运动学积分），订阅 `/cmd_vel` |

**关键文件**
```
s2_esp32_usb/
├── CMakeLists.txt            project(s2_esp32)
├── app-colcon.meta           rmw transport = custom
├── sdkconfig.defaults        4MB flash + UART transport
├── main/
│   ├── main.c                业务（/odom /imu 发布 + /cmd_vel 订阅）
│   ├── esp32_serial_transport.c/h   UART0 传输实现（open/write/read）
│   └── CMakeLists.txt
└── components/               micro_ros_espidf_component（UART 模式，WLAN OFF）
```

---

## 2. 编译固件（首次或改代码后）

```bash
# WSL：一键（含 set-target esp32s3、必要时全量重编 micro-ROS）
bash /mnt/d/DeepseekHarness/three/tests/build_s2.sh
```
产出：`/home/lr/s2_esp32_usb/build/s2_esp32.bin`（约 295KB）。

> ⚠️ 若改过传输类型（app-colcon.meta / sdkconfig），须清 `components/micro_ros_espidf_component/micro_ros_src/{install,build}`、
> `libmicroros.a`、`include`、`esp32_toolchain.cmake` 后重编（否则复用错误架构/旧缓存）。

---

## 3. 烧录固件（CP210x 自动复位，无需按键）

```bash
# WSL；先确认板子透传成功：
ls /dev/ttyUSB0            # 应有设备节点

export IDF_SKIP_CHECK_SUBMODULES=1
cd /home/lr/esp/esp-idf && export IDF_TOOLS_PATH=/home/lr/.espressif && source ./export.sh
cd /home/lr/s2_esp32_usb
python "$IDF_PATH/components/esptool_py/esptool/esptool.py" --chip esp32s3 -p /dev/ttyUSB0 -b 460800 --before=default_reset --after=hard_reset write_flash --flash_mode dio --flash_freq 80m --flash_size 4MB 0x0 build/bootloader/bootloader.bin 0x10000 build/s2_esp32.bin 0x8000 build/partition_table/partition-table.bin
# 看到 "Hash of data verified... Hard resetting" 即成功
```
> `--before=default_reset` 用 CP210x 的 DTR/RTS 自动复位进下载模式，**不需要** BOOT+EN 手动按键。

---

## 4. 启动链路（先 agent → 复位板子）

```bash
# WSL：启动 serial agent（连 /dev/ttyUSB0）
bash /mnt/d/DeepseekHarness/three/tests/run_agent_serial_s2.sh
# 或手动：
pkill -f micro_ros_agent; sleep 1
source /opt/ros/humble/setup.bash
source /home/lr/microros_ws/install/setup.bash
micro_ros_agent serial --dev /dev/ttyUSB0 --baudrate 115200 -v4 &
# 看到 "running... fd: 3"

# 复位板子触发 micro-ROS 客户端连接（必须先 agent 后复位）
python3 /mnt/d/DeepseekHarness/three/tests/reset_board_uart.py
# 一键版：bash tests/reset_and_agent_s2.sh（复位 + 重启 agent + 验证）
```

**预期 agent 日志**：`session established → topic created → publisher/datawriter/subscriber created`

---

## 5. 验证（复活 + 契约）

```bash
source /opt/ros/humble/setup.bash
ros2 topic list          # /cmd_vel /imu /odom (+ 系统话题)
ros2 topic hz /odom      # ~7.5Hz（UART 115200 带宽上限）
ros2 topic hz /imu       # ~7.5Hz
ros2 topic echo /odom --once   # frame odom→base_footprint
ros2 topic pub -1 /cmd_vel geometry_msgs/msg/Twist "{linear: {x: 0.5, y: 0.0, z: 0.0}, angular: {z: 0.3}}"
ros2 topic echo /odom --once   # odom.twist 反馈 0.5/0.3 → 双向通
```

---

## 6. 实测记录（2026-09-09，新板 · USB/UART）

| 项 | 结果 |
|---|---|
| 烧录 | ✅ 295KB / 4MB，Hash verified（CP210x 自动复位） |
| XRCE 会话 | ✅ session established（client_key 0x0E38287F） |
| 话题 | ✅ `/odom` `/imu` `/cmd_vel` 全注册 |
| `/odom` | ✅ `odom→base_footprint`，**~7.5Hz** |
| `/imu` | ✅ `base_link`，**~7.5Hz** |
| `/cmd_vel` | ✅ 订阅就绪（双向验证可做） |

> 频率 ~7.5Hz < 固件 100Hz：UART 115200 波特率带宽限制（XRCE framing 开销）。
> 提高：固件 `esp32_serial_transport.c` `.baud_rate` 与 agent `--baudrate` 同步改 **460800/921600**，可显著提升。

---

## 7. 与 WiFi 路线（s1）对比

| | s1（WiFi/UDP） | s2（USB/UART）✅ 当前 |
|---|---|---|
| 传输 | udp4 :8888 | serial /dev/ttyUSB0 115200 |
| 烧录 | BOOT+EN 手动 + usbipd re-attach | CP210x 自动复位 |
| 中继 | 需 udp_relay.py（Windows↔WSL） | 无 |
| domain | 须两端一致（曾踩坑） | 无此问题 |
| 掉线 | usbipd 复位掉线 | 无 |
| 频率 | ~16Hz | ~7.5Hz（可升波特率） |

---

## 8. 常见坑速查

| 症状 | 原因 | 修复 |
|---|---|---|
| 烧录 `No serial data` | CP210x 未透传/被占用 | `ls /dev/ttyUSB0`；先停 agent/读串口脚本 |
| 烧录报 `Address "dio" must be a number` | 命令被拆断（复制带了 md 的 `>` 前缀 / `\` 续行后有空格） | 用 `tests/flash_vehicle.sh`，或整行复制命令 |
| agent 无 session | 板子先于 agent 启动 | 复位板子（板子固件会自动 ping 重连） |
| 编译错 target | toolchain 缓存是旧 esp32 | 删 `esp32_toolchain.cmake` + `micro_ros_src/{install,build}` 重编 |
| `struct uxrCustomTransport` 未声明 | transport 头缺 include | `.h` 顶部加 `#include <uxr/client/transport.h>` |
| 依赖解析失败 | 残留 esp_usbcdc_transport 组件 | 删除该组件（UART 不需要 TinyUSB） |
| **`/odom` 偶发卡顿（~128ms）** | 固件 `ping_agent` 阻塞主循环 100ms | **v3 固件已修复**（改零阻塞 publish 失败计数） |
| **`/odom` 先有后消失** | 会话重建残留 → agent `invalid client key` | **v3 固件已修复**（软重建）；或跑 `tests/fix_odom_agent.sh` |
| **完全无话题（只有 /parameter_events /rosout）** | ① `ROS_DOMAIN_ID` 不一致（agent 实际在 domain 0）② daemon 缓存 ③ 板子卡死 | `echo $ROS_DOMAIN_ID` 应为 **0**；`ros2 daemon stop`；`tests/probe_and_recover.sh` |
| **板子串口 0 字节（固件卡死）** | v2 固件的 `esp_restart()` 造成重启循环 | v3 已去掉；`tests/probe_and_recover.sh` 复位恢复 |
| agent 报 `invalid client key` | agent 侧会话状态残留 | 重启 agent：`tests/fix_odom_agent.sh` |
| agent 报 `Serial port not found` | 板子未透传 / 串口被占用 | 检查 usbipd attach；确保无 `cat /dev/...` 占用 |
| 读串口看到 `XRCE` 帧但 agent 不收 | 其他进程抢占串口 | ⛔ 不要 `cat` 串口；只用 agent 日志排查 |

> ⛔ **两条铁律**：
> 1. **agent 运行时不要 `cat /dev/robot_mcu`**——会抢占数据并破坏会话（`/odom` 消失的常见人为原因）。
> 2. **`ROS_DOMAIN_ID` 统一为 0**——实测 micro-ROS agent 实际发布在 **domain 0**（即使进程环境变量写 20），
>    用 20 的终端会完全看不到话题。`~/.bashrc` 已改为 0，所有脚本也显式设 0。

### 相关排查脚本

```bash
bash tests/check_env_domain.sh      # 环境自检（domain/daemon/agent）
bash tests/which_domain.sh          # 实测哪个 domain 可见
bash tests/diag_odom.sh             # 一键诊断
bash tests/diag_odom_continuous.sh  # 连续性诊断
bash tests/probe_and_recover.sh     # 探测板子 + 自动恢复（复位板子）
bash tests/fix_odom_agent.sh        # 重启 agent + 复位板子
bash tests/monitor_odom.sh 600&     # 持续监控
```
