# 实验 2-2 实车侧接入清单（Sim-to-Real）

> WSL 侧孪生实验已完成（`sim_run1-3.json`）。本文档用于**实车接入后**完成实车侧。
> 烧录代码已就绪并编译通过：`s2_esp32_usb/main/main.c`（实车版）。

---

## 一、固件已实现功能（`main.c`）

| 模块 | 实现 | 说明 |
|---|---|---|
| micro-ROS | UART0 (GPIO43/44) @460800 | `/odom` `/imu` `/cmd_vel`，含自动重连 |
| 电机驱动 | LEDC 8 通道，20kHz/10bit | M1–M4，每电机 A/B 两脚 |
| 编码器 | PCNT ×4（正交解码） | H1–H4，A 边沿 + B 电平定向 |
| 差速逆解 | `v_l = vx − wz·W/2`，`v_r = vx + wz·W/2` | 用 `CAR_WHEEL_BASE` |
| **编码器里程计** | `Δs=(Δs_l+Δs_r)/2`，`Δθ=(Δs_r−Δs_l)/W` | **替换原占位积分** |
| 控制周期 | 50 Hz | 与孪生侧一致 |

**参数区**（`main.c` 顶部）：
```c
#define CAR_WHEEL_BASE          (0.31f)    // 左右轮距 (m)  ← 图纸值，标定后回填
#define CAR_BASE_SPEED          (0.75f)    // 基础速度 (m/s)
#define MOTOR_WHEEL_DIAMETER_MM (65.0f)    // [待确认] 轮径
#define MOTOR_ENCODER_CIRCLE    (1560.0f)  // [待确认] 编码器一圈脉冲数
#define MOTOR_WHEEL_CIRCLE      (PI * MOTOR_WHEEL_DIAMETER_MM)
#define ENCODER_MM_PER_PULSE    (MOTOR_WHEEL_CIRCLE / MOTOR_ENCODER_CIRCLE)
#define ENCODER_M_PER_PULSE     (ENCODER_MM_PER_PULSE / 1000.0f)
```

---

## 二、参数状态（已按 RacingTask 参考源码确定 ✅）

> 参考源：`E:\桌面\...\RacingTask\RacingTask\src`（motor.h / pwm_motor.h / encoder.h / main.c）

| # | 项 | 当前值 | 来源 | 状态 |
|---|---|---|---|---|
| 1 | 轮周长 `MOTOR_WHEEL_CIRCLE` | **204.2 mm**（≈轮径 65mm） | RacingTask `motor.h` | ✅ 已对齐 |
| 2 | 编码器一圈脉冲 `MOTOR_ENCODER_CIRCLE` | **1040**（13线×减速比20×4倍频） | RacingTask `motor.h` | ✅ 已对齐 |
| 3 | 电机左右分配 | **M1/M2 = 左，M3/M4 = 右** | RacingTask `main.c` | ✅ 已修正 |
| 4 | 编码器左右分配 | H1/H2 = 左，H3/H4 = 右 | 同上（H↔M 对应） | ✅ 已修正 |
| 5 | 轮距 `CAR_WHEEL_BASE` | 0.31 m | RacingTask `main.c` | ⏳ 待实测标定回填 |
| 6 | 基础速度 `CAR_BASE_SPEED` | **0.50 m/s**（保守起步） | 本方案设定 | ✅ |
| 7 | 电机引脚 | M1=4/5, M2=15/16, M3=9/10, M4=13/14 | RacingTask `pwm_motor.h` | ✅ 一致 |
| 8 | 编码器引脚 | H1=6/7, H2=47/48, H3=11/12, H4=1/2 | RacingTask `encoder.h` | ✅ 一致 |
| 9 | PWM | **25 kHz**，死区 **50%**（512/1023） | RacingTask（25kHz / 死区200-400） | ✅ 已对齐 |
| 10 | **编码器方向** | A 边沿增 | — | ⏳ 上电手推验证 |
| 11 | **电机方向** | duty>0 正转 | — | ⏳ 架空试转验证 |

**本轮对烧录代码的修改**（`s2_esp32_usb/main/main.c`）：
1. `CAR_BASE_SPEED` 0.75 → **0.50**（保守起步）
2. `MOTOR_ENCODER_CIRCLE` 1560（占位） → **1040**（实际值）
3. `MOTOR_WHEEL_CIRCLE` → 直接定义 **204.2 mm**（与参考一致）
4. **左右分配修正**：M1/M2=左、M3/M4=右（原误为 M1/M3=左）
5. PWM 频率 20k → **25 kHz**；新增**死区补偿**（`speed_to_duty`：512~1023 映射）
6. `MAX_LINEAR_SPEED` 注释对齐 RacingTask `MOTOR_MAX_SPEED = 1.0`

> ⚠️ 死区补偿必要性：低占空比电机不转，线性映射会导致"低速不动、里程计不累积"。
> 仅剩 #5（轮距标定）与 #10/#11（方向验证）需实车现场确认。

### 重新编译烧录

```bash
# 1) 编译（已通过，312 KB）
bash /mnt/d/DeepseekHarness/three/tests/build_vehicle_fw.sh

# 2) 烧录（推荐用脚本，避免长命令复制出错）
bash /mnt/d/DeepseekHarness/three/tests/flash_vehicle.sh
```

若需手敲 —— **必须整行复制，切勿带上 `> ` 前缀；`\` 续行后不能有空格**：

```bash
source /home/lr/esp/esp-idf/export.sh
cd /home/lr/s2_esp32_usb
python "$IDF_PATH/components/esptool_py/esptool/esptool.py" --chip esp32s3 -p /dev/robot_mcu -b 460800 --before=default_reset --after=hard_reset write_flash --flash_mode dio --flash_freq 80m --flash_size 4MB 0x0 build/bootloader/bootloader.bin 0x10000 build/s2_esp32.bin 0x8000 build/partition_table/partition-table.bin
```

> ⚠️ **报错 `Address "dio" must be a number` 的原因与解决**
> 该错误说明 `--flash_mode` 后的 `dio` 被当成了地址参数 → 命令被拆断。
> 常见原因：① 复制时带上了 markdown 的 `>` 前缀（shell 当成重定向）；
> ② 续行符 `\` 后面有空格，导致命令断行。
> **解决**：用上面的脚本，或把命令整行复制。

---

## 三、实车侧实验流程

### 步骤 2：有效轮距标定（转 1800°）
```bash
# ① 实车就绪（udev 别名 + agent）
bash /mnt/d/DeepseekHarness/three/tests/check_real_ready.sh

# ② 下发原地转 5 圈（1800°），里程计闭环
source /opt/ros/humble/setup.bash
python3 /mnt/d/DeepseekHarness/three/sim2real/sim2real_real.py \
    --mode calib --out /home/lr/sim2real/hw_calib.json

# ③ 现场用记号量实测角（起点/终点画线，量角器或几何法）
#    实测角 θ_real = ____°（人工填入）
```
**计算**：`W_eff = CAR_WHEEL_BASE × 指令角 / 实测角 = 0.31 × 1800 / θ_real`
- 回填 `CAR_WHEEL_BASE` → 重新编译烧录
- 注意：里程计读数为 1800°（固件按图纸轮距推算），**实测角才是真值**

### 步骤 2b：复测 90°
```bash
python3 .../sim2real_real.py --mode check --out /home/lr/sim2real/hw_check90.json
# 目标：实测角 ≈ 90°（误差 <2°）
```

### 步骤 5：实车基线采集 ×3
```bash
for i in 1 2 3; do
  python3 .../sim2real_real.py --mode seq --out /home/lr/sim2real/hw_run$i.json
  # 每次结束：先拍照 → 卷尺量终点 (x,y) → 量角器量朝向 → 再挪车
done
```
**现场记录表**（每次填写）：
| 次 | 照片编号 | 里程计终点 (x,y,θ) | 卷尺实测 (x,y) | 实测朝向 θ | 用时 (s) |
|---|---|---|---|---|---|
| 1 | | | | | |
| 2 | | | | | |
| 3 | | | | | |

---

## 四、WSL 侧已完成部分（可直接用于对照）

| 项 | 状态 | 数据文件 |
|---|---|---|
| 孪生侧真值 ×3 | ✅ | `sim_run1-3.json`（真值 dist 1.234~1.257m，dyaw 92.4~92.6°）|
| 孪生侧里程计 ×3 | ✅ | 同上（odom 与真值差 <0.01m）|
| 等效模型预演（实车侧流程验证）| ✅ | `real_calib.json` / `real_check90.json` / `real_run1-3.json` |
| 标定公式验证 | ✅ | 注入 W_eff=0.33 时，转 1800° 后真值 1636°，反算得 0.33 ✅ |
| 执行器脚本 | ✅ | `sim2real_real.py`（硬件/模型通用）|
| 分析脚本 | ⏳ | 待实车数据到位后生成对比表 |

**孪生侧实测（已完成）**：
| 次 | 真值位移 | 真值转角 | 里程计位移 | 里程计转角 |
|---|---|---|---|---|
| 1 | 1.241 m | 92.39° | 1.243 m | 92.45° |
| 2 | 1.234 m | 92.39° | 1.232 m | 92.23° |
| 3 | 1.257 m | 92.64° | 1.260 m | 92.69° |
| **均值** | **1.244 m** | **92.47°** | **1.245 m** | **92.46°** |

---

## 五、注意事项

1. **实车侧无 `/ground_truth`**：真值只能靠现场卷尺/量角器（孪生侧才有绿轨迹）。
2. **首次上电先架空车轮**：确认转向/计数方向正确后再落地，避免乱冲。
3. **标定前先跑一次小转角**（如 90°）验证编码器方向，否则正负号错会导致里程计反向。
4. 编码器方向若反：把该编码器的 `Hx_A`/`Hx_B` 宏对调，或改 `pcnt_channel_set_edge_action` 的增/减。
5. ⛔ **绝不要用 `cat /dev/robot_mcu` 读串口**（agent 运行时会抢占数据、破坏会话）。
   要看板子状态请查 agent 日志：`tail -20 /tmp/agent_mcu.log`（找 `session established`）。

---

## 六、故障排查（/odom 相关）★2026-09-14 修复

### 6.0 ⚠️ 最重要：ROS_DOMAIN_ID 必须统一为 0

**实测结论**（曾导致"完全无话题"）：

| 位置 | 值 | 说明 |
|---|---|---|
| **micro-ROS agent 实际发布域** | **domain 0** | 即使进程环境变量写着 20，DDS 实际仍在 0 |
| `~/.bashrc`（原） | `export ROS_DOMAIN_ID=20` | → **交互式终端在 20，看不到 agent(0) 的话题** |
| `bash script.sh`（非交互） | 默认 0 | → 脚本能看到 |

**现象**：同一台机器上"有时能收到 /odom、有时完全无话题"。

**修复（已完成）**：
1. `~/.bashrc` 改为 `export ROS_DOMAIN_ID=0`（原值已备份为 `~/.bashrc.bak_*`）
2. 所有实验脚本显式加 `export ROS_DOMAIN_ID=0`
3. agent 启动时 `unset ROS_DOMAIN_ID`（用默认 0）

**自检**：
```bash
echo $ROS_DOMAIN_ID        # 应为 0
ros2 daemon stop           # 清缓存（domain 切换后必须执行）
ros2 topic list            # 应见 /odom /imu /cmd_vel
```

### 6.1 已修复的三个问题

| # | 现象 | 根因 | 修复 |
|---|---|---|---|
| 1 | `/odom` **偶发卡顿**（间隔突增 ~128ms） | 固件 `rmw_uros_ping_agent(100,1)` 每 ~0.5s 执行，**阻塞主循环 100ms** | 改**零阻塞**：靠 `rcl_publish` 返回值计数 |
| 2 | `/odom` **先有后消失** | 会话断开后重建残留 → agent 报 `invalid client key` | v2 曾用 `esp_restart()`；**但实测会导致板子卡死**（见 #3）→ v3 改回**软重建** |
| 3 | **完全无话题 / 板子无数据**（串口 0 字节） | v2 的 `esp_restart()` 使板子陷入重启/等待循环 | **v3 去掉 `esp_restart()`**，断线后 `break` 回外层 → `wait_for_agent()` 重建；阈值放宽到 250（~5s）避免串口抖动误触发 |

### 6.2 固件版本说明

| 版本 | 断线检测 | 断线处理 | 状态 |
|---|---|---|---|
| v1 | `ping_agent(100,1)` 每 0.5s | `rclc_support_fini` 后重建 | ⚠️ 卡顿 |
| v2 | publish 失败计数（零阻塞） | `esp_restart()` | ❌ 板子会卡死 |
| **v3（当前）** | **publish 失败计数 >250** | **break → 软重建** | ✅ 已烧录验证 |

### 6.3 排查流程

```bash
# ① 环境自检（domain / daemon / agent domain）
bash /mnt/d/DeepseekHarness/three/tests/check_env_domain.sh
bash /mnt/d/DeepseekHarness/three/tests/which_domain.sh     # 实测两域哪个可见

# ② 一键诊断
bash /mnt/d/DeepseekHarness/three/tests/diag_odom.sh
bash /mnt/d/DeepseekHarness/three/tests/diag_odom_continuous.sh

# ③ 探测板子 + 自动恢复（停 agent → 读串口 → 复位 → 重启 agent）
bash /mnt/d/DeepseekHarness/three/tests/probe_and_recover.sh

# ④ 持续监控
bash /mnt/d/DeepseekHarness/three/tests/monitor_odom.sh 600&
```

### 6.4 症状 → 处理速查

| 症状 | 可能原因 | 处理 |
|---|---|---|
| **完全无话题**（只有 /parameter_events /rosout） | ① `ROS_DOMAIN_ID` 不一致 ② daemon 缓存 ③ 板子卡死 | ① `echo $ROS_DOMAIN_ID` 应为 0；② `ros2 daemon stop`；③ `probe_and_recover.sh` |
| 先有后消失 | 板子/agent 会话异常 | v3 固件（软重建）已修复；或 `fix_odom_agent.sh` |
| 偶发卡顿（~128ms） | v1 固件 ping 阻塞 | 升级 v3 固件 |
| 板子串口 0 字节 | 固件卡死 | `probe_and_recover.sh`（复位板子） |
| 频率仅 ~33Hz（非 50Hz） | UART 460800 带宽上限 | 正常，可接受 |
| `invalid client key` | agent 侧会话残留 | 重启 agent |
| `Serial port not found` | 板子未透传 / 串口被占用 | 检查 usbipd；勿 `cat` 串口 |

> ⛔ **两条铁律**：
> 1. **不要 `cat /dev/robot_mcu`**（agent 运行时会抢占数据、破坏会话）
> 2. **domain 必须统一为 0**（agent 实际发布域；用 20 会看不到话题）
