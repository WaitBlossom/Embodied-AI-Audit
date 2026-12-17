# 交接：当前状态与下一步（C02 实车标定）

> ⚠️ **2026-12-14 硬件勘误**：实车板是 **MicroROS-V2 控制板（YB-EET01-V2.0）**，雷达是 **YDLIDAR T-mini Plus**（UART1 GPIO17/18 @230400，启动命令 `0xA5 0x60`）。本文中按 V1 板（4 路电机/不同编码器脚）和 EAI X3 Pro（115200、三角雷达协议）写的引脚与协议均不适用于当前实车；按 V2 改正后的 WiFi 固件见 `~/ProjectLab/s3_esp32_wifi`。


- 最后更新：2026-10-13
- 配套文档：`docs/DEBUG_LOG_问题与调试记录.md`（问题与根因全表）
- 本文用途：**下次实测前先读这一份**，读完即可直接接着干

---

## 1. 一句话现状

读数链路（编码器 → micro-ROS → `/odom`）已验证可用，固件死区已修正并重烧，
执行器脚本的滑行缺陷（D1）已修并离线验证通过。
**现在唯一卡住的是：缺一次"车头贴地面标记"的现场实测残角，`W_eff` 算不出来。**
固件速度增益偏大（C1）仍是未修项，但它**不影响轮距标定**（见 DEBUG_LOG C1）。

> ✅ 2026-10-13 已完成的代码改动见本文 §4。

---

## 2. 环境与固件的确切状态（不要记错）

| 项 | 值 |
|---|---|
| 固件工程 | `/home/lr/s2_esp32_usb`（`main/main.c`，`main/CMakeLists.txt` 指向它） |
| **固件 md5** | **`71c560c4147e871ecd8d221ebe9e3fce`**（回填死区后的版本） |
| 上一版（已作废） | `751b282df956adb38b10b066318fe51d` |
| `MOTOR_DUTY_MIN` | **613**（`main/main.c:143`，60% 死区） |
| `CAR_BASE_SPEED` | 0.50（`main.c:88`）—— **已知偏小约 4 倍，见 C1，未修** |
| `CAR_WHEEL_BASE` | 0.31（`main.c:85`）—— 待标定回填 |
| PUB 波特率 | 460800（用户决定暂不改 921600） |
| `ROS_DOMAIN_ID` | **0** |
| `/odom` 实测频率 | 32.06 Hz（契约 50 Hz，带宽受限） |
| `/imu` QoS | **BEST_EFFORT**（订阅端必须匹配，否则收不到） |
| 串口别名 | `/dev/robot_mcu` = MCU，`/dev/robot_lidar` = 雷达 |
| 自检开关 | `MOTOR_SELFTEST=1`、`MOTOR_DEADZONE_SWEEP=1` 仍为 ON（`main.c:74-77`） |

---

## 3. ★ 当前唯一阻塞：要一次现场实测角

### 3.1 为什么卡住

`calib_calc.py` 需要两个角度：

```
W_eff = W_drawing × |odom| / real
        0.31      ×  turn_accum_deg / 现场实测角
```

`odom` 这一侧**已经有了**（`data/real_calib_20261013_run2.json`），
现场实测角**还没有** —— 前两次 calib 跑的时候人不在车边、没贴标记。

### 3.2 ★ 滑行修好之后，量角变简单了：**不用数圈，只量残角**

`turn()` 已经改成**闭环到 `/odom`**（见 §4）：不管过冲多少，循环都会把 odom 累计角
拉回 1800°（±1.5°）。于是：

- 车停下时 odom 一定报 ≈1800°
- 物理上它转了 `1800° × (W_cfg / W_true)`，也就是**接近但不等于 5 圈**
- 量到的残角 `θ_r` 就是"odom 与真值的差"，**构造上就是个小角度**

→ **整圈数一定是 5**（轮距误差 10% 以内时成立），**只需在起始朝向贴标记、量残角**。

```
实测总转角 = 5 × 360 + θ_r        （θ_r 带符号：车比 5 圈转多了为正）

python3 /home/lr/sim2real/calib_calc.py \
        --json /home/lr/ProjectLab/lab2/data/real_calib_20261013.json \
        --residual +7.5
```

`--residual` 是 2026-10-13 新加的选项，会自动取整圈数并换算总转角。

**口径已统一**：JSON 里 `turn_accum_deg` 与 `dyaw_deg` 现在同口径
（都含停稳阶段），**D2 那个坑已经不存在了**。

> ⚠️ 注意：`data/real_calib_20261013_run2.json` 是**旧代码**跑出来的，
> 它的 `turn_accum_deg = 1804.36°` 不含滑行。下一轮 calib 重跑后要用新文件。

### 3.3 现场操作步骤

**方法 A —— 地面胶带（推荐，最直观）**

1. 地面沿**车头方向**贴一条 30–40 cm 胶带（或用一把直尺/铅笔指向车头）→ 这是"起始朝向"
2. 车放回起点，车头对准这条线
3. 跑 calib（降速后约 **30 s**，转 5 圈；**整圈数已知是 5，不用数**，录像也行）
4. 停稳后，再沿车头方向贴第二条线
5. 量两条线的夹角 = 残角 `θ_r`（应该是个**小角度**，几度到十几度；
   如果量出来几十度，先怀疑标记没贴准或在打滑）

**方法 B —— 长杆放大（读数更准）**（出处：`lab2/实测原理.md`）

用肉眼对着车头量 5° 根本看不清，用杠杆放大：

1. 取一根 1 m 以上的直硬杆，胶带固定在车上，朝车头正前方伸出
2. 在杆尖对应的地面贴标记胶带，对准杆尖
3. 跑 calib
4. 量"起点标记 → 杆尖最终位置"的直线距离 `s`，以及偏向哪一侧

```
Δ(度) = s / R × 57.3        R = 杆长

例：R = 1.0 m，s = 87 mm → Δ = 0.087/1.0 × 57.3 ≈ 5.0°
```

| 杆尖落在起始标记的哪一侧 | θ_real |
|---|---|
| 逆时针一侧（车转多了） | 1800° + Δ |
| 顺时针一侧（车转少了） | 1800° − Δ |

拿不准就两侧都记下，`/odom` 的正负能帮判方向。

### 3.4 量完之后

```bash
python3 /home/lr/sim2real/calib_calc.py \
        --json /home/lr/ProjectLab/lab2/data/real_calib_20261013_run3.json \
        --residual <现场量到的残角，带符号>
```

输出 `W_eff` → **回填 `/home/lr/s2_esp32_usb/main/main.c:85` 的 `CAR_WHEEL_BASE`**
→ 重烧（`scripts/build_flash.sh`）→ 复测。

---

## 4. ✅ 已完成的代码改动（2026-10-13）

改动文件：`/home/lr/sim2real/sim2real_real.py`、`/home/lr/sim2real/calib_calc.py`
（已同步到 `lab2/sim2real/`，md5 一致）

| 改动 | 内容 |
|---|---|
| **降转速** | calib 的 `n.wz_cmd` 由 `1.5` → **`0.35`**，`timeout` 90 → 180 |
| **修滑行（D1）** | `turn()` 重写为「提前刹车 → 停稳 → 残差闭环修正」三段式 |
| **超时放宽** | `check` 的 `turn` timeout 30 → 60 |
| **新选项** | `calib_calc.py` 加 `--residual`，现场只需量残角 |

### 4.1 `turn()` 新逻辑

```python
① 粗转：按**实测角速度** × TURN_COAST_S 估算滑行量，提前刹车
        （而不是转到位才切断指令）
② 停稳：下发 0 速 TURN_SETTLE_S=0.7s，等车真正停住，期间读数继续入账
③ 修正：重读 odom 求残差 err，用与该残差匹配的短脉冲闭环逼近，
        允许**反向**修正（转过头就往回转），直到 |err| ≤ TURN_TOL_DEG=1.5°
        来回震荡时脉冲时长自动减半
```

关键点：**残差修正基于实测滑行量，不依赖模型预测** —— 所以被控对象参数
（摩擦、电池电压、载重）变了也照样收敛。

副作用（好的）：`accum` 现在含停稳阶段，`turn_accum_deg` 与 `dyaw_deg` **同口径**，
D2 那个坑自动消失。

### 4.2 离线验证（不用连硬件）

`scripts/test_turn_sim.py`：用桩件替换 `rclpy`，被控对象用**实测参数**建模
（死区曲线 5 个实测点 + 落地负载系数 0.575 + 一阶时间常数 τ=0.265 s），
先跑**旧版** `turn()` 反证模型可信，再跑新版验证收敛。

```
【第 0 步】模型可信度反证
  旧版模拟滑行 60.4°  vs  实测 run2 65.94°   → 相对误差 8.4% ✓

【第 1 步】新版收敛性
      90° / wz0.35  → 实车残角 -0.67°   PASS
      90° / wz0.60  → 实车残角 +1.60°   PASS
     360° / wz0.35  → 实车残角 +1.87°   PASS
    1800° / wz0.35  → 实车残角 +1.81°   PASS   （耗时 29.1 s）
    1800° / wz1.50  → 实车残角 -0.47°   PASS   （耗时 12.2 s）

【第 2 步】鲁棒性（故意把被控对象设偏）
      τ=0.20 负载0.45 → 残角 1.17°  PASS
      τ=0.40 负载0.75 → 残角 1.42°  PASS
      τ=0.55 负载0.80 → 残角 1.13°  PASS
      τ=0.10 负载0.30 → 残角 0.52°  PASS
```

**最大实车残角 1.87°**，`check` 的目标是 ≤5°。

> ⚠️ 这个仿真验证的是**控制环收敛**，不是轮距对不对
> （仿真里 odom 就是真值）。轮距真值仍然只能靠现场量角。

### 4.3 关于降速的实际效果（别期望过高）

因为固件速度增益偏大（C1），降低指令转速**不会按比例降**：
`wz` 1.5 → 0.35 只降了 4.3 倍指令，实际角速度大约从 249 °/s 降到 ~70 °/s
（死区补偿把任何非零指令直接推到 duty 613 的起转点，那里已经 ~0.29 m/s）。

**但目的达到了**：转速降下来 → 打滑显著减小 → `W_eff` 更接近真值。
精度则由 ③ 的残差修正兜底。

### 4.4 仍未修

- **C1 固件速度增益**（三选一未定：改 `CAR_BASE_SPEED` / 按实测曲线补偿 / 加轮速闭环 PID）
- C2 波特率、C4 TF 树、C6 提示文本

---

## 5. 完整后续流程（拍板后照着走）

```
①  现场贴"起始朝向"标记、放车对准                ← 人工
②  跑 calib（约 30s，车转 5 圈）                bash scripts/run_calib.sh
   （脚本末尾会打印拆解结果，并提示下一步）
③  停车后贴第二条线，量残角 θ_r（小角度）        ← 人工
④  算 W_eff                                     calib_calc.py --json … --residual <θ_r>
⑤  回填 CAR_WHEEL_BASE (main.c:85) + 重烧       bash scripts/build_flash.sh
⑥  复测 90°                                     python3 sim2real_real.py --mode check --turn-deg 90
    目标：误差 ≤5°（滑行已修，离线验证残角 ~1.9°）
⑦  主序列 ×3                                    python3 sim2real_real.py --mode seq --out real_run{n}.json
⑧  替换掉 lab2/sim2real/ 下作废的 real_run*.json
```

> `run_calib.sh` 现在写到 `data/real_calib_20261013_run3.json`，
> **不会覆盖** run1/run2 的历史数据。

### 关于第 ⑧ 步

`lab2/sim2real/` 下现有 `real_calib.json`、`real_check90.json`、`real_run1..3.json`，
**这些是早先跑的、在电源开关 OFF / 死区未修的前提下产出的，应当作废重跑**。
`sim_run1..3.json`（仿真侧）可保留作对照。

---

## 6. 恢复现场的命令

```bash
# 0) WSL 保活（否则发行版空闲退出会掉 USB）
nohup setsid sleep 7200 &

# 1) 透传两个 USB 设备（漏一个 udev 别名就会串）
usbipd attach --wsl Ubuntu-22.04 --busid 1-3
usbipd attach --wsl Ubuntu-22.04 --busid 1-13

# 2) 确认谁是谁
bash /home/lr/ProjectLab/lab2/scripts/who_is_who.sh

# 3) 起 agent
bash /home/lr/ProjectLab/lab2/scripts/agent_and_enc_test.sh

# 4) 快速体检：/odom 有没有数据
timeout 5 ros2 topic echo /odom --once

# 5) 跑标定
bash /home/lr/ProjectLab/lab2/scripts/run_calib.sh

# 6) 拆解结果（累计角/滑行/平均角速度/净位移）
python3 /home/lr/ProjectLab/lab2/scripts/analyze_calib.py \
        /home/lr/ProjectLab/lab2/data/real_calib_20261013.json
```

---

## 7. 踩坑速查（下次别再踩）

| 症状 | 立刻想到 |
|---|---|
| 起 agent 报缺 `.so` | 两个都要 source：`/opt/ros/humble` + `/home/lr/microros_ws/install` |
| `micro_ros_agent: Permission denied` | PATH 撞同名目录 → 用绝对路径 |
| `AMENT_TRACE_SETUP_FILES: unbound variable` | 脚本里 `set -u` → 改 `set +u` |
| 脚本莫名被杀 | `pkill -f micro_ros_agent` 自杀 → 写 `"micro_ros[_]agent"` |
| `/imu` 一条都收不到 | QoS 要 `BEST_EFFORT` |
| `/dev/robot_mcu` 没了 | 只 attach 了一个 USB 设备，别名串到雷达 → 两个都 attach |
| 抓不到启动日志 | 自写 DTR/RTS 复位无效 → 用 `esptool --after hard_reset` 或按 RST |
| **电机全不动** | **先量驱动板 VM 电压 / 看电源开关**，别先怀疑固件 |
| 串口数据乱 | **绝不 `cat /dev/robot_mcu`**，会从 agent 手里抢走串口 |

---

## 8. 关键数字速查

| 量 | 值 | 来源 |
|---|---|---|
| 满量程空载轮速 | **2.138 m/s** | 死区扫描 100% 档 |
| 空载死区起始点 | duty **613**（60%） | 死区扫描 |
| 编码器 | 1040 脉冲/圈，轮周长 204.2 mm | `main.c:91-92` |
| calib 指令 `wz`（新） | **0.35 rad/s = 20.1 °/s** | `sim2real_real.py:238` |
| calib 指令 `wz`（旧） | 1.5 rad/s = 85.9 °/s | 已改 |
| calib 实测角速度（旧 wz） | **249 °/s**（旧指令的 **2.90 ×**） | run2 |
| calib 实测角速度（新 wz，估算） | ~70 °/s | 按实测曲线推算 |
| calib 转 1800° 耗时（新） | ~30 s | 仿真 |
| calib run2 累计角 | 1804.36°（旧代码，不含滑行） | run2 JSON |
| calib run2 滑行 | **65.94°** | run2 JSON |
| calib run2 总转角 | 1870.30° | run2 JSON |
| calib run2 净位移 | **2.34 mm**（run1 是 122 mm） | run2 JSON |
| turn() 残差实测精度 | **≤1.87°**（离线仿真，4 组扭曲参数） | `test_turn_sim.py` |
| turn() 残差死区 | 1.5° | `TURN_TOL_DEG` |
| `/odom` 单帧 | ~730 B | 带宽估算 |
| 50 Hz 所需带宽 | ~72.5 kB/s（460800 实有 ~46 kB/s） | 带宽估算 |
