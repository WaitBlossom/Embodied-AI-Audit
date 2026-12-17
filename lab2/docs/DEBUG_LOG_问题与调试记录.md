# C02 实车调试记录与问题清单

- 日期：2026-10-13
- 范围：C02《本体升级装配与 Sim-to-Real 基线实验》实车侧
  （ESP32-S3 固件 `s2_esp32_usb` + micro-ROS agent + `sim2real_real.py`）
- 现场：车已装配，电池 2S 7.4 V，USB 走 usbipd 透传到 WSL2 Ubuntu-22.04

> 本文只记录**问题、根因与证据**，不写结论性实验数据。
> 实验数据见 `实测记录_20261013_microROS.md`、`自检记录_20261013_开关打开后.md`。

---

## 0. 一句话现状

**读数链路（编码器 → micro-ROS → /odom）已完全打通并验证；
出力链路恢复后重新自检通过；执行器脚本的滑行缺陷（D1）已修并经离线仿真验证
（残角 ≤1.87°）；但标定仍卡在"缺一次带地面标记的实测残角"。
固件速度增益偏大（C1）未修，且不影响轮距标定。**

---

## 1. 问题总表

| # | 类 | 现象 | 根因 | 状态 |
|---|---|---|---|---|
| A1 | 供电 | 四路电机全不动、完全无声，连跑三次 | **车上电源开关没拨到 ON**，驱动板 VM 无电 | ✅ 已关闭 |
| A2 | 供电 | 怀疑电池没电 | 误判；开关 OFF 时现象与电池没电逐字节相同 | ✅ 已关闭 |
| A3 | 环境 | `/dev/robot_mcu` 反复消失 / 名字串到 `robot_lidar` | usbipd 只透传一个设备时 WSL vhci 端口号变化 | ⚠️ 有规避手段，未根治 |
| B1 | 工具 | `capture_boot.py` 自写的 DTR/RTS 复位从未生效 | 模块未实现真正的复位时序 | ✅ 已绕过 |
| B2 | 工具 | `identify_devices.py` 把雷达口判成 MCU | 判据只看"有没有数据" | ✅ 已用 `probe_port.py` 替代 |
| B3 | 环境 | agent 起不来：`librmw_fastrtps_shared_cpp.so` 等缺失 | 只 source 了 `/opt/ros/humble` | ✅ 已修 |
| B4 | 环境 | `nohup: 'micro_ros_agent': Permission denied` | PATH 里撞到同名**目录** | ✅ 已修 |
| B5 | 环境 | `setup.bash: AMENT_TRACE_SETUP_FILES: unbound variable` | 脚本里 `set -u` | ✅ 已修 |
| B6 | 工具 | `pkill -9 -f micro_ros_agent` 把自己那个 shell 杀了 | 命令行自身含该字符串 | ✅ 已修 |
| B7 | 环境 | `/imu` 收不到数据，提示 incompatible QoS | `/imu` 是 BEST_EFFORT，订阅端用了默认 RELIABLE | ✅ 已修 |
| C1 | 固件 | 速度指令被放大约 3–4 倍 | `CAR_BASE_SPEED = 0.50` 被当作 PWM 满量程基准，与实测满量程 2.14 m/s 不符 | ❌ **未修** |
| C2 | 固件 | `/odom` 只有 32 Hz（契约 50 Hz） | 460800 baud 带宽到顶（需 ~72.5 kB/s，实有 ~46 kB/s） | ❌ 未修（可选择 921600） |
| C3 | 固件 | `/imu` 内容是伪造的 | 只有 2 个 publisher，编码器诊断借壳塞进 `/imu` 未用字段 | ⚠️ **需主动申报** |
| C4 | 固件 | TF 树断开 | 固件发 `odom→base_footprint`，launch 发 `base_link→laser_frame`，无桥接 | ❌ 未修 |
| C5 | 固件 | 死区补偿值偏小 | `MOTOR_DUTY_MIN` 原为 512（50%），实测起始点在 613（60%） | ✅ 已回填 613 |
| C6 | 固件 | 自检提示串仍硬编码"当前 512 = 50%" | 回填 `MOTOR_DUTY_MIN` 时漏改提示文本 | ⚠️ 仅提示文本，不影响功能 |
| D1 | 方法 | `turn()` 退出循环后仍滑行 ~66° | 只发 0 速 0.3 s，无二次修正；车在高速自转，惯性大 | ✅ **已修**（提前刹车 + 残差闭环，见 §5.1） |
| D2 | 方法 | `turn_accum_deg` 与 `dyaw_deg` 对不上 | 前者只累计到循环退出，后者含滑行；差值=滑行量 | ✅ 已解释 |
| D3 | 方法 | 首次 calib 净位移 122 mm（本该原地转） | 车落地/打滑；第二次复现降到 2.34 mm | ✅ 已复现对比 |
| E1 | 未决 | `W_eff` 标定值 | **缺现场带标记的实测角** | ⏳ 待实测 |

---

## 2. A 类：供电器件

### A1 — 四路电机全死（本次最大的坑）

**现象**：连续三次自检，四路电机在 85% duty 下编码器全为 `+0`，死区扫描到 100% 仍为 0，
现场确认**轮子完全不动、无任何电机声**。

**误导性**：板子上 USB 时 ESP32 / 编码器 / micro-ROS 全部正常工作 —— 有启动日志、
有 `/odom` 话题、编码器手转有读数。所以"板子上电了"看起来成立。

**根因**：这块板子上 **USB 供电与电池 VM 是两条独立的供电通路**。
电源开关在 OFF 时，USB 仍然给 MCU 和编码器供电（电源指示灯也照常亮），
但 H 桥的 VM 被切断 → 逻辑全活、电机全死。

**证据**：开关拨到 ON 后重跑自检，四路正反转全部正常：

```
[静置基线] 电机未驱动 2s -> 编码器 +0 +0 +0 +0    ✓
[M1(左前)] 正转 duty=+869 -> 编码器 +6070 | 反转 duty=-869 -> 编码器 -6057
[M2(左后)] 正转 duty=+869 -> 编码器 +6134 | 反转 duty=-869 -> 编码器 -6034
[M3(右前)] 正转 duty=+869 -> 编码器 +5673 | 反转 duty=-869 -> 编码器 -5614
[M4(右后)] 正转 duty=+869 -> 编码器 +5503 | 反转 duty=-869 -> 编码器 -5453
[M1..M4] ✓ 正反转都正常（编码器也正常）
```

正反转**符号正确**，因此：

- ✓ 不需要交换任何 `pin_fwd` / `pin_rev`
- ✓ `main.c:231-232` 的左右编码器 A/B 对调（镜像补偿）是对的
- ✓ 电机引脚映射与亚博官方 GPIO 表逐脚一致

**教训（写进报告）**：
> **"板子上电了" ≠ "电机上电了"。** 电源指示灯亮不能证明 VM 存在。
> 排查"电机不动"时，第一步应该是**确认驱动板 VM 端的实测电压**，而不是先怀疑固件。

**证据文件**：`logs/boot_switchon.log`、`docs/自检记录_20261013_开关打开后.md`

### A2 — 电池误判

开关 OFF 时，"四路全死"的现象与"电池没电"**逐字节相同**。中途换过一块满电电池，
输出完全一样 —— 这本身就是"不是电池问题"的强证据，但当时未识别。

**可复用判据**：换新电池后现象**逐字节不变** → 大概率不是电源容量问题，而是**通路问题**。

### A3 — USB 串口别名漂移（未根治）

**现象**：`/dev/robot_mcu` 反复消失；有时它变成了雷达口。

**根因**：udev 规则绑的是 `KERNELS`（WSL 虚拟端口号），而
**WSL vhci 的端口编号取决于 usbipd 的 attach 集合与顺序，不是物理端口**。

实测：只透传一个 CP210x 时，MCU 落在虚拟端口 `1-1`，被规则命名成 `robot_lidar`
→ `/dev/robot_mcu` 消失。两个设备都 attach 后才正确落到 `1-1` / `1-2`。
busid 也从 `1-13` 变成了 `1-3 + 1-13`。

**附加因素**：WSL 发行版空闲会自动退出，退出时 usbipd 的 attach 全部脱落。

**现有规避**：

```bash
# 保活，防止 WSL 空闲退出
nohup setsid sleep 7200 &
# 两个设备都要 attach
usbipd attach --wsl Ubuntu-22.04 --busid 1-3
usbipd attach --wsl Ubuntu-22.04 --busid 1-13
# 不确定谁是谁时，逐个判定
bash scripts/who_is_who.sh
```

**根治方向**：改用 `ID_SERIAL` / `ID_SERIAL_SHORT`（CP210x 序列号）绑定，而不是 `KERNELS`。

---

## 3. B 类：工具链与环境

| # | 现象 | 根因 | 修法 |
|---|---|---|---|
| B1 | 抓不到启动日志；偶尔"抓到了"其实是 406 KB 纯 XRCE 噪声 | `capture_boot.py` 自写的 DTR/RTS 复位**从来没生效过**。第一次能抓到，纯粹因为 `idf.py flash` 刚烧完顺手复位、恰好赶上 | 用 `esptool --chip esp32s3 -p $PORT --after hard_reset flash_id` 复位后立即读（`scripts/reset_and_capture.sh`）；脚本加 `NO_RESET=1` 只读模式。或直接按板上 RST 键 |
| B2 | `identify_devices.py` 报 `ttyUSB0 -> MCU (ESP32-S3, micro-ROS XRCE)` | 判据只统计"有没有数据"，而雷达口在 115200 下也有大量 `0xAA 0x55` 流 | 改用 `scripts/probe_port.py`：统计 `0xAA55` 频次 + 检索 ASCII 标记（`XRCE`/`ESP-ROM`/`S2:`/`自检`…） |
| B3 | agent 起不来，报 `error while loading shared libraries: librmw_fastrtps_shared_cpp.so`；修好后又报 `libmicro_ros_msgs__rosidl_typesupport_cpp.so` | 只 source 了 `/opt/ros/humble/setup.bash`，缺 `microros_ws` 的库路径 | **两个都要 source**：<br>`source /opt/ros/humble/setup.bash`<br>`source /home/lr/microros_ws/install/setup.bash` |
| B4 | `nohup: failed to run command 'micro_ros_agent': Permission denied` | PATH 里 `micro_ros_agent` 撞到一个**同名目录** | 用绝对路径：`/home/lr/microros_ws/install/micro_ros_agent/lib/micro_ros_agent/micro_ros_agent` |
| B5 | `setup.bash: line 8: AMENT_TRACE_SETUP_FILES: unbound variable` | 脚本用了 `set -u`，而 ROS 的 `setup.bash` 会引用未定义变量 | 脚本开头改 `set +u` |
| B6 | 脚本跑着跑着自己被杀（exit 9） | `pkill -9 -f micro_ros_agent` —— **命令行自身含该字符串**，`-f` 匹配到了自己 | 写成 `pkill -9 -f "micro_ros[_]agent"`（正则括号避免自匹配） |
| B7 | 订阅 `/imu` 收不到任何消息，提示 `incompatible QoS. No messages will be received` | `/imu` 是 `rclc_publisher_init_best_effort`，订阅端用了默认 RELIABLE | 订阅端显式：`QoSProfile(depth=50, history=KEEP_LAST, reliability=BEST_EFFORT)` |

**另一条操作约束（容易犯）**：**永远不要 `cat /dev/robot_mcu`** —— 会把串口从 agent 手里抢走。

---

## 4. C 类：固件缺陷

### C1 — 速度指令被放大约 3–4 倍（★ 最严重，直接影响 sim-to-real 结论）

**现象**：发 `/cmd_vel` 的 `wz = 1.5 rad/s`（= 85.9 °/s），实车实测角速度 **249 °/s**，
是指令的 **2.90 倍**。

**根因链**：

`main.c:88` 定义 `CAR_BASE_SPEED = 0.50f`，它被当成 **PWM 满量程的速度基准**
（`main.c:426-428` 与 `main.c:511` 的 `vmax`）：

```c
float vmax = (CAR_BASE_SPEED > 0.0f) ? CAR_BASE_SPEED : 0.5f;
int d_l = speed_to_duty(v_left  / vmax);
int d_r = speed_to_duty(v_right / vmax);
```

但**实测满量程远大于 0.50 m/s**。由死区扫描（100% duty 档，0.7 s 计 7622 脉冲）：

```
7622 / 0.7 = 10889 脉冲/s
10889 / 1040 脉冲/圈 = 10.47 圈/s
10.47 × 0.2042 m/圈 = 2.138 m/s     ← 空载满量程
```

对账 calib 那一档：

```
wz=1.5 → v_wheel_cmd = 1.5 × 0.31/2 = 0.2325 m/s
ratio = 0.2325 / 0.50 = 0.465
duty  = 613 + 0.465 × (1023-613) = 804
死区扫描在 duty 804 附近（716→0.756 m/s，818→1.240 m/s）≈ 1.17 m/s（空载）

空载 1.17 / 0.2325 = 5.0×    落地打滑后实测 2.90×
```

**性质**：固件是**纯开环 PWM**，没有轮速闭环。所以这个增益误差
**随电池电压和载重漂移**——这不是一个可以一次修好的常数。

**影响**：

- 实车任何速度都不等于仿真/指令速度 → **sim-to-real 的速度维度结论目前不可信**
- 影响 D1 的滑行量（转速越快滑行越大）
- **不影响轮距标定公式**：`odom/real = W_true/W_cfg`，与速度增益无关
  （见 `main.c:450` `dtheta = (ds_r - ds_l) / CAR_WHEEL_BASE`，编码器计数与速度增益解耦）

**修复候选（按代价排序）**：

1. **改基准**：把 `CAR_BASE_SPEED` 改成实测满量程 2.14 —— 改动最小，
   但只在一种电压/载重下准
2. **按实测曲线做分段/多项式死区补偿**：用死区扫描表反查 duty，
   比线性映射准得多（扫描数据已足够拟合）
3. **加轮速闭环 PID**（用 PCNT 反馈）：唯一能真正闭合 sim-to-real 速度环的做法，
   但改动最大

### C2 — `/odom` 只有 32 Hz

契约 50 Hz，实测 32.06 Hz。**不是固件算不过来**（`main.c:629` 定时器仍是 20 ms/50 Hz），
是串口带宽到顶：

| 项 | 值 |
|---|---|
| `/odom` 单帧 | ~730 B |
| `/imu` 单帧 | ~620 B |
| 每周期合计 | ≈ 1450 B |
| 50 Hz 需要 | ≈ **72.5 kB/s** |
| 460800 baud 8N1 实有 | ≈ **46 kB/s** |
| 推导上限 | ≈ 32 Hz（与实测 32.06 吻合） |

**注**：`/imu` 里塞的编码器诊断数据白占约 43% 带宽。去掉可多出约 14 Hz 余量。

**修复方向**：`esp32_serial_transport.c:18` 波特率 460800 → 921600，
且 agent 端 `--baudrate` 必须同步。（本次用户决定暂不动，留 460800。）

### C3 — `/imu` 是伪造的（需主动申报）

`main.c:529-550` 的注释写得很直白：只有 2 个 publisher（`main.c:611-619` 记录了
"新增第 3 个 publisher 会创建失败并导致整个会话反复重建"），
于是编码器诊断借壳塞进 `/imu` 的未用字段：

```c
/*   linear_acceleration.x = ENC_L1  H1 GPIO6/7   左前
 *   linear_acceleration.y = ENC_L2  H2 GPIO47/48 左后
 *   angular_velocity.x    = ENC_R1  H3 GPIO11/12 右前
 *   angular_velocity.y    = ENC_R2  H4 GPIO1/2   右后   */
imu.linear_acceleration.z = 9.81f;      /* 常数，不是测量值 */
```

**即：`/imu` 不是惯性测量单元，是一个借壳发布的编码器诊断通道。**

板上其实**有真实的 6 轴 IMU**，却没有发布任何一帧真实测量值。
按 C02 的审计口径，这属于**必须主动申报的偏差**，不能当成"IMU 就位"打勾了事。

### C4 — TF 树断开

固件发 `odom → base_footprint`（`main.c:621-626`），launch 发 `base_link → laser_frame`，
中间缺 `base_footprint → base_link` 的桥接 → TF 树实际是断成两截的。

### C5 — 死区补偿偏小（已修）

原来 `MOTOR_DUTY_MIN = 512`（50%），但死区扫描实测：

```
 20% (duty= 204) -> +0
 30% (duty= 306) -> +0
 40% (duty= 409) -> +0
 50% (duty= 511) -> +0        ← 原值在这里，轮子纹丝不动
 60% (duty= 613) -> +1049     ← 真正起始点
 70% (duty= 716) -> +2694
 80% (duty= 818) -> +4422
 90% (duty= 920) -> +6142
100% (duty=1023) -> +7622
```

后果：低速度指令映射到 `[512, 1023]` 的低端 → 实际下发 512 → **电机完全不动**，
而 `/odom` 读到 0 脉冲。C02 的 `SLOW_ZONE = 0.08` 正落在这个受影响区间。

**已回填** `main.c:143`：

```c
#define MOTOR_DUTY_MIN  (613)   /* 死区：60%。由 2026-10-13 开机自检的死区扫描实测回填：
                                 *   20~50%(204~511) 全为 +0；60%(613) 起转(+1049/0.7s)。
                                 * ⚠️ 该值在【车轮架空/空载】下测得，是下限；负载下死区更高。*/
```

固件 md5：`751b282df956adb38b10b066318fe51d` → **`71c560c4147e871ecd8d221ebe9e3fce`**

**必须记住的局限**：613 是**空载测的下限**，负载下真实死区只会更高。
落地后应重新扫一次。

### C6 — 提示文本未同步（小）

回填 `MOTOR_DUTY_MIN` 时漏改了固件里打印建议的字符串，
自检仍会输出"建议 MOTOR_DUTY_MIN = 613（当前 512 = 50%）"。
**仅提示文本，不影响功能**，但会让后续读日志的人误判。

---

## 5. D 类：实验方法缺陷（`sim2real_real.py`，直接影响交付数据）

### D1 — `turn()` 退出循环后滑行约 66°（★ 直接判死 `check` 模式）

`sim2real_real.py:114-133` 的 `turn()`：

```python
while time.time() < t_lim:
    rclpy.spin_once(self, timeout_sec=0.01)
    cur = self.odom[2]
    accum += norm_ang(cur - prev)
    prev = cur
    if abs(accum) >= tgt:
        break                      # ← 就地退出，最后发的指令仍是满速 wz
    w = self.wz_cmd if (tgt - abs(accum)) > math.radians(5) else self.wz_cmd * 0.35
    self.drive(0.0, w)
self.spin_for(0.3, phase + '_brake')   # ← 只发 0 速 0.3 s
self.last_turn_deg = math.degrees(accum)
```

问题：

1. 循环退出时**最后一次下发的指令是满速**
2. "刹车"只是连发 0 速 0.3 s，**没有等车停稳，也没有二次修正**
3. 车在 249 °/s 自转，惯性大，0.3 s 内基本按原速继续转

**实测滑行量**：

| 轮次 | `turn_accum_deg` | 终点 `dyaw_deg` | 总转角 | **滑行** |
|---|---|---|---|---|
| run1 | 1809.31° | 111.96° | 1911.96° | **102.65°** |
| run2 | 1804.36° | 70.30° | 1870.30° | **65.94°** |

**后果**：`check` 模式的目标是"转 90°，误差 ≤5°"，而滑行一次就是 66° —— 
旧实现下**这个模式不可能达标**。`seq` 里的 90° 转身同样被污染。

#### 5.1 已修：三段式 `turn()`（2026-10-13）

```python
① 粗转：按**实测角速度** × TURN_COAST_S=0.35s 估算滑行量，**提前刹车**
        （而不是转到位才切断指令）
② 停稳：下发 0 速 TURN_SETTLE_S=0.7s，等车真正停住，期间读数继续入账
③ 修正：重读 odom 求残差 err，用与该残差匹配的短脉冲闭环逼近，
        允许**反向**修正（转过头就往回转），直到 |err| ≤ TURN_TOL_DEG=1.5°
        来回震荡时脉冲时长自动减半
```

设计要点：**残差修正基于实测滑行量，不依赖模型预测**，
所以地面摩擦/电池电压/载重变了也照样收敛。

**离线验证**（`scripts/test_turn_sim.py`，桩件替换 rclpy，
被控对象用实测参数建模：死区曲线 5 点 + 负载 0.575 + 一阶 τ=0.265s）：

| 步骤 | 结果 |
|---|---|
| 模型可信度反证（跑旧版算法） | 滑行模拟 60.4° vs 实测 65.94°，误差 8.4% ✓ |
| 新版 5 组目标角（90/360/1800 × wz 0.35/0.60/1.5） | 实车残角全部 ≤ **1.87°** |
| 鲁棒性（τ 0.10~0.55、负载 0.30~0.80 故意设偏） | 全部 ≤ **1.42°** |

**副作用（好的）**：`accum` 现在含停稳阶段，`turn_accum_deg` 与 `dyaw_deg`
**变成同口径**，D2 那个坑自动消失。

#### 5.2 顺带降低 calib 转速

`n.wz_cmd` 由 `1.5` → `0.35`。

⚠️ 因为固件速度增益偏大（C1），**降速不会按比例**：
指令降了 4.3 倍，实际角速度大约只从 249 °/s 降到 ~70 °/s
（死区补偿把任何非零指令推 duty 613 的起转点，那里已经 ~0.29 m/s）。

但目的达到了：转速降下来 → 打滑显著减小 → `W_eff` 更接近真值。

### D2 — `turn_accum_deg` 与 `dyaw_deg` 对不上（已解释）

- `turn_accum_deg`（`sim2real_real.py:132`）= 循环内**逐步累加 wrapped yaw 增量**，
  在 `break` 那一刻冻结 → **不含滑行**
- `dyaw_deg`（`sim2real_real.py:188`）= `norm_ang(end - start)`，`o1` 在
  `stop(1.0, 'settle')` **之后**才读 → **含滑行**

两者差值 = 滑行量，恒等式已验证（见 D1 表）。

**注意**：这曾导致 `calib_calc.py`（取 `turn_accum_deg`，不含滑行）
与现场用标记量到的最终朝向（含滑行）**口径不一致**。

**✅ 已在 §5.1 的修复中消除**：新的 `accum` 全程累计（含停稳），
两个字段现在只差 360 的整数倍。`calib_calc.py` 另加 `--residual` 选项，
现场直接量小角度残角即可，不必再纠结口径。

### D3 — 原地转的净位移

| 轮次 | 净位移 | 说明 |
|---|---|---|
| run1 | **122 mm** | 明显打滑/漂移，数据不可用 |
| run2 | **2.34 mm** | 干净的原地转，**采用这一轮** |

同一份代码两次跑出 50 倍差异 → 说明**放置姿态/地面摩擦对结果影响极大**，
标定必须重复多次取一致值，并记录每次的净位移作为有效性判据。

---

## 6. E 类：未决

| # | 项 | 卡在哪 |
|---|---|---|
| E1 | `W_eff` 有效轮距标定 | **缺一次带地面标记的现场实测残角**（见交接文档） |
| E2 | 921600 波特率 | 用户决定暂不动，留 460800 |
| E3 | C1 速度增益修法 | 三选一未定（改基准 / 曲线补偿 / 闭环 PID） |
| E4 | ~~D1 滑行修正~~ | ✅ 2026-10-13 已修（§5.1） |
| E5 | TF 树 / udev 绑定 | 未修 |
| E6 | 固件回填后需重跑 `check`/`seq` | 等 E1 出结果 |

---

## 7. 时间线（本次）

1. 起 agent、抓启动日志、摸话题 → 发现 `/odom` 32 Hz、`/imu` 伪造（C2/C3）
2. 自检三次全死 → 误判电池（A2）
3. 手转轮子逐路验证编码器 → 证明**读数链路完好**（`docs/实测记录_20261013_microROS.md`）
4. 怀疑电源开关 → 拨 ON → 自检**全过**（A1 关闭）
5. 死区扫描 → 回填 `MOTOR_DUTY_MIN = 613` → 重烧固件（C5）
6. calib run1 → 净位移 122 mm、滑行 103°
7. 用户"重新跑" → calib run2 → 净位移 2.34 mm、滑行 66°、角速度 2.9×
8. 定位 C1（速度增益）与 D1（滑行）→ **卡在缺现场实测角**
9. 用户决定"降低转速 + 修滑行" → 重写 `turn()` 为三段式、calib wz 1.5→0.35、
   `calib_calc.py` 加 `--residual` → 离线仿真验证（残角 ≤1.87°，4 组扭曲参数全过）
10. → **仍卡在缺现场实测残角**，等下一次到车边

---

## 8. 复现环境速查

```bash
# 0) WSL 保活 + attach 两个 USB 设备（漏一个别名就会串）
nohup setsid sleep 7200 &
usbipd attach --wsl Ubuntu-22.04 --busid 1-3
usbipd attach --wsl Ubuntu-22.04 --busid 1-13

# 1) 确认谁是谁
bash /home/lr/ProjectLab/lab2/scripts/who_is_who.sh

# 2) 起 agent
bash /home/lr/ProjectLab/lab2/scripts/agent_and_enc_test.sh

# 3) 跑标定
bash /home/lr/ProjectLab/lab2/scripts/run_calib.sh

# 4) 拆解结果
python3 /home/lr/ProjectLab/lab2/scripts/analyze_calib.py <json>
```

**铁律**：
- `ROS_DOMAIN_ID` 必须是 `0`
- 脚本开头必须 `set +u`（ROS setup.bash 会炸）
- **绝不 `cat /dev/robot_mcu`**（把串口从 agent 手里抢走）
- 串口出问题先看拓扑：`scripts/who_is_who.sh`，别猜

---

## 9. 证据文件索引

| 文件 | 内容 |
|---|---|
| `logs/boot_switchon.log` | 开关打开后的自检全过记录（A1 的关键证据） |
| `logs/boot.log`, `logs/boot_after_battery.log` | 三次全死的原始日志 |
| `logs/enc_watch.log` | 逐轮手转编码器验证（读数链路完好） |
| `data/real_calib_20261013_run2.json` | calib run2 原始数据（采用这一轮） |
| `data/real_calib_20261013.json` | 同一次 run2 的原始输出 |
| `docs/自检记录_20261013_开关打开后.md` | 自检 + 死区扫描原始输出 |
| `docs/实测记录_20261013_microROS.md` | 话题/频率/带宽账/手转验证 |
| `docs/自检记录_20261013.md` | 早期误判记录（已作废，留档对比） |
