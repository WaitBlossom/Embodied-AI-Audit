# ROS 2 查看 WiFi 图传模块画面 — 操作文档

> **2026-12-14 更新（硬件/链路）**：实际控制板为 **MicroROS-V2（YB-EET01-V2.0）**，雷达为 **T-mini Plus**（UART1 GPIO17/18，230400）。Windows 侧中转改为 `udp_relay_route.py`：监听 UDP 9999，按来源 IP 分流（相机 `10.197.238.131` → 本机源端口 42001 → WSL 9999 demux → agent 10001；板子 → 源端口 42002 → demux → agent 10002），两个 agent 均在 `ROS_DOMAIN_ID=20`。相机串口配置未变：`wifi_mode:2`、`sta_ssid:Cool_Li`、`sta_pd:123456li`、`ros2_ip:10.197.238.59`、`domain_id:20`。

- 更新日期：2026-11-11
- 环境：Windows 11 + WSL2 Ubuntu 22.04 + ROS 2 Humble
- 设备：亚博 ESP32 WiFi 图传模块（组号 G42）
- 说明：本文档在 `~/ProjectLab/lab5/` 与 `~/yahboomcar_ws/` 各放一份，内容相同。

---

## 1. 数据链路

```
ESP32 图传模块  sta_ip 10.197.238.131:随机端口
        │  UDP → 10.197.238.59:9999
        ▼
Windows 11（局域网 IP 10.197.238.59）
        udp_relay.py  监听 0.0.0.0:9999
        每个模块源端口分配一个独立上游 socket，双向转发
        │  UDP → 172.21.226.90:9999（WSL NAT 地址）
        ▼
WSL2 Ubuntu 22.04
        micro-ros-agent udp4 --port 9999（守护脚本自动拉起）
        │  XRCE-DDS → Fast DDS
        ▼
ROS 2 Humble，domain 20
        /espRos/esp32camera  sensor_msgs/msg/CompressedImage（best_effort）
        │
        └─ ros2 run yahboom_esp32_camera sub_img
             ├─ 窗口 color_image（WSLg 显示，640x480，带 FPS 叠加）
             ├─ 发布 /esp32_img（bgr8）
             └─ 发布 /usb_cam/image_raw/compressed（供 App）
```

关键点：WSL 是 NAT 网络，局域网里的模块直接连不到 WSL，所以必须经过 Windows 上的 UDP 中转。模块端 `ros2_ip` 保持配成 **Windows 的局域网 IP**，不需要改。

---

## 2. 前置条件（一次性配置）

1. **模块侧**（已配置好，换网络时才需要重配）
   - STA 连接与电脑相同的 WiFi（cool_li）
   - `ros2_ip` = Windows 局域网 IP（10.197.238.59）
   - 微 ROS 代理端口 9999
   - 固件 `domain_id` = 20（默认值）

2. **Windows 防火墙**允许 UDP 9999 入站（管理员 PowerShell）：
   ```powershell
   New-NetFirewallRule -DisplayName 'micro-ROS UDP 9999' -Direction Inbound `
       -Protocol UDP -LocalPort 9999 -Action Allow -Profile Any
   ```
   如果 WSL 侧仍然收不到包，再补 Hyper-V 防火墙规则：
   ```powershell
   New-NetFirewallHyperVRule -Name 'WSL-udp-9999' -Direction Inbound `
       -VMCreatorId '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}' `
       -Protocol UDP -LocalPorts 9999 -Action Allow
   ```

3. **WSL 必须保持 NAT 网络**
   `C:\Users\Lenovo\.wslconfig` 保持原来的三行（memory/processors/swap），**不要**加：
   ```
   networkingMode=mirrored
   ```
   实测镜像网络会让 Fast DDS 的 UDP 发现失效（talker/listener 都匹配不上）。

4. **Python 环境** numpy < 2（否则 cv2 / cv_bridge 报 `_ARRAY_API not found`）：
   ```bash
   python3 -m pip install --user "numpy<2"
   ```

5. 课程包已编译（改了 `sub_img.py` 后要重新执行）：
   ```bash
   source /opt/ros/humble/setup.bash
   cd ~/yahboomcar_ws && colcon build --packages-select yahboom_esp32_camera
   ```

---

## 3. 每次启动步骤（顺序固定）

### 3.1 查 WSL 的 IP

Windows 下执行：
```
wsl -d Ubuntu-22.04 hostname -I
```
一般是 `172.21.226.90`，**WSL 重启后会变**，中转参数要跟着改。

### 3.2 Windows 上启动 UDP 中转

```
cd C:\Users\Lenovo\ros2-camera-bridge
python udp_relay.py 172.21.226.90 9999 9999
```

正常输出：
```
down rcvbuf = 8,388,608
listening on 0.0.0.0:9999  <->  172.21.226.90:9999
[+] new client 10.197.238.131:xxxxx -> local xxxxx
```
`down` 和 `up` 都在增长，说明双向包都通。

### 3.3 WSL 里启动 micro-ROS 代理（守护进程）

```bash
setsid nohup bash ~/scripts/agent_watchdog.sh > /tmp/agent_watchdog.out 2>&1 < /dev/null &
```

确认监听：
```bash
ss -lun | grep 9999
```

### 3.4 给图传模块断电，再上电

**中转或代理任一重启后都必须做这一步。** 模块端保留了旧会话，不会自动重新握手。

成功标志（`/tmp/agent9999.log`）：
```
create_client ... create
establish_session ... session established
create_publisher ... publisher created
create_datawriter ... datawriter created
```

### 3.5 打开画面

```bash
bash ~/scripts/start_sub_img.sh
```

等价手动命令：
```bash
source /opt/ros/humble/setup.bash
source ~/yahboomcar_ws/install/setup.bash
export ROS_DOMAIN_ID=20
ros2 run yahboom_esp32_camera sub_img
```

会弹出 `color_image` 窗口（WSLg，任务栏里能看到）。

---

## 4. 验证命令

```bash
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=20

# 话题是否存在
ros2 topic list -t
# /espRos/esp32camera [sensor_msgs/msg/CompressedImage]

# 发布/订阅端数量与 QoS
ros2 topic info -v /espRos/esp32camera

# 不开窗口，直接收帧验证（约 20 秒，打印帧数/大小/fps）
python3 ~/scripts/cam_save.py best_effort
# 期望：frames>0，fps≈4，saved /tmp/frame_first.jpg
```

> `cam_save.py reliable` 会得到 `frames=0`，这正好用来确认 QoS 问题。

---

## 5. 关键约束与已知问题

| 现象 | 原因 | 处理 |
|---|---|---|
| domain 0 里看不到话题 | 模块固件 `domain_id=20` | 所有命令加 `ROS_DOMAIN_ID=20` |
| 话题存在但收 0 帧 | 模块发布端是 **best_effort**，订阅端默认 reliable 匹配不上 | 订阅端显式 `ReliabilityPolicy.BEST_EFFORT` |
| 代理进程退出，日志有 `BadParamException` / `deserialization error` | 图传偶发坏包触发代理解包异常 | 守护脚本会自动重启代理；**模块要断电重上电** |
| 查看节点报 `corrupt JPEG` / `TypeError: not a numpy array` | 丢包导致 JPEG 不完整 | 已加容错：坏帧丢弃继续跑 |
| 画面上下颠倒 | 模块安装方向与课程翻转方向不一致 | 改 `sub_img.py` 的 `cv.flip(frame, -1)`，或用 `SET_Camera.py` 设置模块 |
| 画面约 1 fps | `cv.imshow` + WSLg 刷新限制；模块原始约 4 fps | 正常现象，不影响取帧 |
| `cv2 ... _ARRAY_API not found` | numpy 2.x 与 apt 版 cv2 不兼容 | `pip install --user "numpy<2"` |
| WSL 重启后没数据 | WSL IP 变了 / 中转没重启 | `hostname -I` 取新 IP，重启中转，再给模块断电 |
| 中转 `up=0` 一直不动 | 代理未启动或模块旧会话 | 起代理 + 模块断电 |

**QoS 说明（对 `sub_img.py` 的修改）**：原始代码 `create_subscription(..., 1)` 使用默认 reliable，收不到任何帧。现在改为：

```python
from rclpy.qos import QoSProfile, ReliabilityPolicy
cam_qos = QoSProfile(depth=10, reliability=ReliabilityPolicy.BEST_EFFORT)
self.create_subscription(CompressedImage, '/espRos/esp32camera', self.handleTopic, cam_qos)
```

同时对解码失败做了保护：

```python
try:
    frame = self.bridge.compressed_imgmsg_to_cv2(msg)
except Exception as exc:
    self.get_logger().warn(f'decode failed, drop frame: {exc}')
    return
if frame is None:
    self.get_logger().warn('corrupt JPEG frame, dropped')
    return
```

---

## 6. 画面方向调整

模块提供 TCP 8888 控制口，可设置 `vflip` / `mirror`：

```bash
python3 ~/yahboomcar_ws/SET_Camera.py
# 输入模块 IP：10.197.238.131
```

- `@vflip:1@` + `@mirror:1@` 相当于 180° 旋转；
- 与节点里的 `cv.flip(frame, -1)` 是叠加关系，按实际画面选择其一即可。

---

## 7. 本方案新增 / 修改的文件

| 文件 | 作用 |
|---|---|
| `C:\Users\Lenovo\ros2-camera-bridge\udp_relay.py` | Windows 侧 UDP 双向中转（8 MB 接收缓冲） |
| `~/scripts/agent_watchdog.sh` | 代理守护，崩溃自动重启，日志超 20 MB 清空 |
| `~/scripts/start_sub_img.sh` | 一键启动查看节点（domain 20） |
| `~/scripts/cam_save.py` | 命令行收帧验证工具 |
| `~/yahboomcar_ws/src/yahboom_esp32_camera/sub_img.py` | 改为 best_effort QoS + 坏帧容错 |

日志位置：
- 代理日志 `/tmp/agent9999.log`，崩溃记录 `/tmp/agent_crash.log`
- 守护进程输出 `/tmp/agent_watchdog.out`

---

## 8. 停止服务

```bash
# 代理（守护脚本和代理一起停）
for p in $(pgrep -f 'agent_watchdog[.]sh'); do kill $p; done
for p in $(pgrep -f 'micro[_-]ros[_-]agent .*udp4'); do kill $p; done

# 查看节点
for p in $(pgrep -f 'yahboom_esp32_camera[.]sub_img'); do kill $p; done
```

> 注意：不要用 `pkill -f 关键字`，模式会匹配到你自己正在执行的 shell（之前踩过，进程被自己杀掉，退出码 15）。用上面带方括号的写法。

Windows 侧中转窗口按 Ctrl+C 即可。

---

## 9. 清理说明（2026-11-11）

已删除本次排查过程中产生、后续实测不再需要的文件：

- `~/scripts/` 下除 `agent_watchdog.sh`、`start_sub_img.sh`、`cam_save.py` 之外的诊断脚本（DDS 配对测试、组播/单播测试、日志分析、echo 服务、LAN 扫描等）
- `/tmp` 下的日志、截图、测试帧
- Windows `ros2-camera-bridge` 下的测试发送脚本和截图（仅保留 `udp_relay.py`）
- 临时防火墙脚本 `%TEMP%\wsl_fw_9999.ps1`
- `~/yahboomcar_ws/src/` 下重复的 `build/`、`install/`、`log/` 以及 `*Zone.Identifier` 元数据文件

删除项都可以按需重新生成；不影响 `~/yahboomcar_ws/build`、`install` 里的实际运行文件。
