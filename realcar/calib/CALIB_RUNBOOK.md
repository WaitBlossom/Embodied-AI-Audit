# 实车四电机（lab2 底盘 + RacingTask 轮速闭环）标定操作卡

固件：`~/ProjectLab/s3_esp32_wifi/main/main.c`（2026-12-25 起，参考 S1 RacingTask 源码）。

当前常量（main.c）：

```c
#define CAR_WHEEL_BASE        (0.2987f) /* 第2轮 rotation 2.560/2.443=1.0477 × 轮周长修正 0.9899：0.288×0.9899×1.0477 */
#define MOTOR_WHEEL_CIRCLE    (196.1f)  /* 两轮标定：204.2×0.9701=198.1 → ×0.9899=196.1 mm */
#define MOTOR_ENCODER_CIRCLE  (1040.0f) /* 13线 × 减速比20 × 4倍频 */
#define MOTOR_MAX_SPEED       (1.0f)    /* /cmd_vel 线速度上限 (m/s) */
/* 速度闭环：10ms 增量式 PID，kp=1.0 ki=0.2 kd=0.2（同 RacingTask motor.c） */
/* 死区：200/400 PWM ticks = 50% 满量程（10bit LEDC 512/1023，同 RacingTask pwm_motor.h） */
```

硬件映射（四电机，对齐 lab2 / RacingTask）：

| 电机 | 正转脚(PWM) | 反转脚 | 编码器 |
|---|---|---|---|
| M1 左前 | GPIO5 | GPIO4 | H1A=6, H1B=7 |
| M2 左后 | GPIO16 | GPIO15 | H2A=47, H2B=48 |
| M3 右前 | GPIO9 | GPIO10 | H3A=11, H3B=12（右侧 A/B 对调） |
| M4 右后 | GPIO13 | GPIO14 | H4A=1, H4B=2（右侧 A/B 对调） |

> 雷达 M_CTR(GPIO17)：4 电机占满 LEDC 8 通道，改用普通 GPIO 恒高 = 默认 6Hz。

## 0. 前置

- 链路先起好（Windows `udp_relay_route.py` + WSL `start_wsl_wifi_stack.sh`，domain 20）。
- 车放在**平整地面**，前方/四周留空。
- 工具：**卷尺**（测距离）、**记号/量角器**（测转角）。
- 每个子命令会先等你回车，再自动驱动、停稳，然后问你现场实测值。

```bash
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=20
cd /home/lr/ProjectLab/realcar/calib
```

## 1. 轮周长 + 编码器（直线距离）

```bash
python3 calib_v2.py distance --v 0.20 --t 3
```

1. 车头贴起始线 → 回车 → 车以 0.20 m/s 前进约 3 秒停下（PID 闭环）。
2. 卷尺量**实际前进距离**，填进去。
3. 输出：`MOTOR_WHEEL_CIRCLE` 修正值（或 `--wheel-mm 65` 解出 `MOTOR_ENCODER_CIRCLE`）。
4. 记录：2026-12-25 第1轮 v=0.3/3s：`k = 0.848/0.874 = 0.9701` → 204.2→198.1；
   第2轮 `k = 0.855/0.864 = 0.9899` → 198.1→**196.1 mm**（已回填，复测应 ≈1.0）。

## 2. 轮距（原地转）

```bash
python3 calib_v2.py rotation --w 0.40 --t 6
```

1. 车摆正，车头对准地面**起始标记**（贴胶带/指墙边）→ 回车 → 原地转约 6 秒停下。
2. 量车头**最终朝向 vs 起始标记**的实际夹角（度），填进去（取绝对值）。
3. 输出：`CAR_WHEEL_BASE` 修正值。
   - 比值 >1 → 车"转不够" → 轮距调大；<1 → 调小。
4. 记录：2026-12-25 第1轮 odom/实测 = 2.307/2.409 = 0.9579（旧轮周长 204.2 固件）→ 0.31×0.9701×0.9579 = 0.288 m；
   第2轮（WC=198.1/WB=0.288 固件）2.560/2.443 = 1.0477 → 0.288×0.9899×1.0477 = **0.2987 m**（已回填）。

## 3. 速度闭环校验（不再回填 CAR_BASE_SPEED）

```bash
python3 calib_v2.py speed --v 0.30 --t 4
```

1. 车头贴起始线 → 回车 → 车以指令 v (m/s) 跑 4 秒。
2. 卷尺量实际距离 → 输出实测平均车速与 PID 跟踪误差（目标 ±10%）。
3. 闭环后 `CAR_BASE_SPEED` 不再是 PWM 满量程基准（旧版 C1 4× 增益问题已消除）；
   若误差大，查电机是否四轮都转 / 编码器计数 / PID 日志。

## 4. 死区（RacingTask 值，一般不动）

死区 = PID 输出叠加的起转偏置：RacingTask `PWM_MOTOR_DEAD_ZONE=200` / 满量程 400 ticks = **50%**，
换算 10bit LEDC = **512**（`PWM_TICK_DEAD_ZONE` 宏），与 lab2 `MOTOR_DUTY_MIN=512` 一致。
闭环 PID 会自己把输出顶过实际机械死区，所以该常数不精确也能跑；确实要重测可临时开固件死区扫描。

## 5. 回填 + 重建烧录 + 复测

1. 把 `distance` / `rotation` 输出填回 `s3_esp32_wifi/main/main.c` 的对应 `#define`。
2. 重建烧录：
   ```bash
   cd ~/ProjectLab/s3_esp32_wifi
   source ~/esp/esp-idf/export.sh
   idf.py build
   idf.py -p PORT flash    # UART0 / Type-C；端口以实际为准
   ```
3. 复测：`distance` 再跑一次，里程计报的距离应与卷尺**基本一致（误差 <3%）**；`rotation` 转 90° 复测角度误差 ≤5°。

## 备注

- 里程计的 `/odom` twist 字段是**指令值不是实测值**（固件把 cmd_vx/cmd_wz 直接填进 twist），
  所以测速度必须靠"距离/时间"，不能信 twist；轮速闭环的实测值可从 `/imu` 借壳字段看四路编码器增量。
- 每次改完常量必须**重新烧录**才生效；odom 是固件侧按常量算的，改 ROS 侧无用。
- 标定值会随电池电压轻微漂移，建议在**满电**下量。
