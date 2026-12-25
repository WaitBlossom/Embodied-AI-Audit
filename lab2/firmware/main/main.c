/*
 * s2_esp32_usb — ESP32-S3 micro-ROS 固件（实车版 · v6 调试版）
 *
 * v6（2026-12-25）：电机控制改为参考 RacingTask 的 10ms 增量式 PID 轮速闭环
 *   （kp=1.0 ki=0.2 kd=0.2，目标速度单位 m/s，死区 200/400 ticks = 10bit 512/1023），
 *   替代旧的开环 speed_to_duty 映射 → 修复 C1「速度增益 4×」。
 *   四电机数量 / 引脚 / 正反转极性 / 编码器（右侧 A/B 对调）仍对齐 RacingTask。
 *
 * v5 相对 v4 的改动：
 *  ⑤ 【修断线检测】v4 靠 rcl_publish 返回值判定 agent 丢失，但串口传输下
 *     "写 UART 本地永远成功" → g_pub_fail 永不增长 → 板子抱着死会话不放，
 *     agent 重启后接不上，必须复位板子才能重连（现场实测：无 agent 时
 *     仍以 14kB/s 狂发 XRCE）。改为每 500ms 主动 ping（超时仅 5ms，
 *     不会打乱 20ms 的 /odom 周期），连续 ≈3s 失败即判定断线并重建会话。
 *  ⑥ 【加诊断话题】新增 /enc_raw（geometry_msgs/Twist，100ms 一帧）：
 *       linear.x = ENC_L1(H1 GPIO6/7)   linear.y = ENC_L2(H2 GPIO47/48)
 *       linear.z = ENC_R1(H3 GPIO11/12) angular.x = ENC_R2(H4 GPIO1/2)
 *       angular.y = 当前航向（对照用）
 *     手转任意一个轮子即可看出是哪一路在计数 —— 不必先知道左右。
 *     实现上走 /imu 的未用字段（不新增 publisher：实测第 3 个 publisher
 *     会创建失败并导致会话反复重建）：
 *       imu.linear_acceleration.x/y = ENC_L1/ENC_L2 增量
 *       imu.angular_velocity.x/y    = ENC_R1/ENC_R2 增量
 *
 * v4 相对 v3 的改动（对照 S1 RacingTask 参考源码逐条核对）：
 *  ① 【重要修正】恢复「每电机 2 路 PWM」，共 8 路 LEDC 通道。
 *     v3 曾误判「S3 的 LOW_SPEED_MODE 只有 CH0~3」，砍成 1 PWM + 1 GPIO。
 *     实测 ESP-IDF v5.4 的 S3 头文件：
 *       soc_caps.h     : SOC_LEDC_CHANNEL_NUM (8)，无 SOC_LEDC_SUPPORT_HS_MODE
 *       gpio_sig_map.h : LEDC_LS_SIG_OUT0_IDX(73) … LEDC_LS_SIG_OUT7_IDX(80)
 *     → S3 没有 HS 模式，8 个通道全在 LOW_SPEED_MODE 下可用。v3 的判断错误。
 *     而且 1 PWM + 1 GPIO 的接法会把「反转」写成 (PWM,1) = 刹车/反转交替、
 *     占空比被取反 —— 反转基本失效（原地转向必用反转）。
 *  ② 【极性对齐参考】参考 pwm_motor.c 里 M1/M2 的 pwma 是 M1B/M2B（故意对调，
 *     因为左右侧电机镜像安装）：
 *         M1 forward = GPIO5 PWM / GPIO4 = 0
 *         M2 forward = GPIO16 PWM / GPIO15 = 0
 *         M3 forward = GPIO9  PWM / GPIO10 = 0
 *         M4 forward = GPIO13 PWM / GPIO14 = 0
 *     本文件按此表定义「正转脚 / 反转脚」。
 *  ③ 【诊断能力】新增脱离 micro-ROS 的开机自检：电机正/反转 + 编码器回读 +
 *     死区扫描。v3 的 motor_set() 只在 timer_callback 里调用，而 timer 要等
 *     agent 连上才建立 → 「通信问题」与「硬件问题」根本分不开。
 *  ④ 【7.4V 适配】死区扫描直接测出「能转起来的最小占空比」，据此回填
 *     MOTOR_DUTY_MIN（物理常数必须有测量出处）。
 *
 * ⚠️ 自检会让车轮真的转动！测完把 MOTOR_SELFTEST / MOTOR_DEADZONE_SWEEP 改回 0。
 */

#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <string.h>
#include <math.h>

#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "driver/uart.h"
#include "driver/ledc.h"
#include "driver/pulse_cnt.h"
#include "driver/gpio.h"

#include "esp32_serial_transport.h"
#include <rcl/error_handling.h>
#include <rcl/rcl.h>
#include <rclc/executor.h>
#include <rclc/rclc.h>
#include <rmw_microros/rmw_microros.h>
#include <geometry_msgs/msg/twist.h>
#include <nav_msgs/msg/odometry.h>
#include <sensor_msgs/msg/imu.h>

static const char *TAG = "S2";   /* 日志标签（须在使用前声明）*/

/* ==================== 调试开关 ==================== */
#define MOTOR_SELFTEST          1   /* 开机电机+编码器自检（不依赖 agent）→ 测完改 0 */
#define MOTOR_DEADZONE_SWEEP    1   /* 开机死区扫描（约 7s）→ 测完改 0 */
#define PIN_TEST                0   /* 引脚翻转测试（量万用表用，1Hz）→ 平时 0 */

/* ==================== 小车参数（对齐 RacingTask 参考源码）==================== */
#define PI                              (3.14159265358979f)
#define DEG_TO_RAD(deg)                 ((deg) * PI / 180.0f)

// 左右轮距 (m)：2026-12-25 第二轮 rotation odom/实测 = 2.560/2.443 = 1.0477，
// 并乘轮周长修正 0.9899 → 0.288 × 0.9899 × 1.0477 = 0.2987 m（RacingTask 图纸值 0.31）
#define CAR_WHEEL_BASE                  (0.2987f)

// 巡航参考速度 (m/s)：闭环后速度由 /cmd_vel 直接以 m/s 给定，仅作参考
#define CAR_BASE_SPEED                  (0.50f)

/* 编码器脉冲转距离系数（对齐 RacingTask motor.h）
 * 2026-12-25 两轮实测标定：0.9701（204.2→198.1）→ 0.9899（198.1→196.1 mm） */
#define MOTOR_WHEEL_CIRCLE              (196.1f)    // 轮周长 mm（标定值；RacingTask 原值 204.2 ≈ 轮径65mm）
#define MOTOR_ENCODER_CIRCLE            (1040.0f)   // 一圈脉冲 = 13线 × 减速比20 × 4倍频
#define ENCODER_MM_PER_PULSE            (MOTOR_WHEEL_CIRCLE / MOTOR_ENCODER_CIRCLE)
#define ENCODER_M_PER_PULSE             (ENCODER_MM_PER_PULSE / 1000.0f)

/* 运动限幅（MAX_LINEAR_SPEED 对齐 RacingTask MOTOR_MAX_SPEED = 1.0）*/
#define MAX_LINEAR_SPEED                (1.0f)      // m/s
#define MAX_ANGULAR_SPEED               (2.0f)      // rad/s

/* ---- 轮速闭环（参考 RacingTask motor.c / motor.h / pwm_motor.h）---- */
#define MOTOR_PID_PERIOD_MS             (10)        // RacingTask MOTOR_PID_PERIOD
#define MOTOR_MAX_SPEED                 (1.0f)      // RacingTask MOTOR_MAX_SPEED
#define MOTOR_PID_KP                    (1.0f)      // RacingTask motor.c 实参
#define MOTOR_PID_KI                    (0.2f)
#define MOTOR_PID_KD                    (0.2f)
#define PWM_TICK_MAX                    (400)       // RacingTask 10MHz / 25kHz
#define PWM_TICK_DEAD_ZONE              (200)       // RacingTask PWM_MOTOR_DEAD_ZONE（50% 满量程）
#define PWM_TICK_ACTIVE                 (PWM_TICK_MAX - PWM_TICK_DEAD_ZONE)  // PID 输出上限 200
/* 每 10ms 一个编码器脉冲对应的线速度 (m/s) */
#define PULSE_TO_MPS                    (ENCODER_M_PER_PULSE / (MOTOR_PID_PERIOD_MS / 1000.0f))

/* ==================== 引脚定义（对齐 RacingTask pwm_motor.h）==================== */
#define M1A_GPIO    4
#define M1B_GPIO    5
#define M2A_GPIO    15
#define M2B_GPIO    16
#define M3A_GPIO    9
#define M3B_GPIO    10
#define M4A_GPIO    13
#define M4B_GPIO    14

/* 编码器 A/B 相 */
#define H1A_GPIO    6
#define H1B_GPIO    7
#define H2A_GPIO    47
#define H2B_GPIO    48
#define H3A_GPIO    11
#define H3B_GPIO    12
#define H4A_GPIO    1
#define H4B_GPIO    2

/* 左右侧电机/编码器映射（M1 左前、M2 左后、M3 右前、M4 右后）*/
#define MOTOR_L1    0
#define MOTOR_L2    1
#define MOTOR_R1    2
#define MOTOR_R2    3
#define ENC_L1      0
#define ENC_L2      1
#define ENC_R1      2
#define ENC_R2      3

/* ==================== 电机（LEDC ×8，语义对齐参考 bdc_motor_mcpwm）====================
 * 参考源码的行为（每个电机两个脚都接驱动板逻辑输入）：
 *     forward : 正转脚 = PWM，反转脚 = 0
 *     reverse : 正转脚 = 0，  反转脚 = PWM
 *     coast   : 两脚都 = 0
 *     brake   : 两脚都 = 1
 * PWM 25kHz，满量程 400 ticks、死区 200 → 有效 50%..100%（400 → 1023 换算）
 */
#define LEDC_MODE       LEDC_LOW_SPEED_MODE
#define LEDC_TIMER      LEDC_TIMER_0
#define LEDC_FREQ_HZ    25000
#define LEDC_RES        LEDC_TIMER_10_BIT      /* 0..1023 */
#define MOTOR_DUTY_MAX  (1023)
#define MOTOR_DUTY_MIN  (512)   /* 死区：50%。⚠️ 7.4V 下必须用自检的死区扫描实测回填 */

typedef struct {
    int pin_fwd;                /* 正转时输出 PWM 的脚 */
    int pin_rev;                /* 反转时输出 PWM 的脚 */
    ledc_channel_t ch_fwd;
    ledc_channel_t ch_rev;
} motor_t;

/* 正转脚 = 参考源码的 pwma 脚（M1/M2 为 B 脚，M3/M4 为 A 脚）*/
static motor_t motors[4] = {
    { M1B_GPIO, M1A_GPIO, LEDC_CHANNEL_0, LEDC_CHANNEL_1 },   /* M1 左前 */
    { M2B_GPIO, M2A_GPIO, LEDC_CHANNEL_2, LEDC_CHANNEL_3 },   /* M2 左后 */
    { M3A_GPIO, M3B_GPIO, LEDC_CHANNEL_4, LEDC_CHANNEL_5 },   /* M3 右前 */
    { M4A_GPIO, M4B_GPIO, LEDC_CHANNEL_6, LEDC_CHANNEL_7 },   /* M4 右后 */
};

#if MOTOR_SELFTEST
static const char *MOTOR_NAME[4] = { "M1(左前)", "M2(左后)", "M3(右前)", "M4(右后)" };
#endif

static void motors_init(void)
{
    ledc_timer_config_t tcfg = {
        .speed_mode = LEDC_MODE,
        .timer_num  = LEDC_TIMER,
        .duty_resolution = LEDC_RES,
        .freq_hz    = LEDC_FREQ_HZ,
        .clk_cfg    = LEDC_AUTO_CLK,
    };
    ESP_ERROR_CHECK(ledc_timer_config(&tcfg));

    for (int i = 0; i < 4; i++) {
        ledc_channel_config_t c = {
            .speed_mode = LEDC_MODE,
            .timer_sel  = LEDC_TIMER,
            .intr_type  = LEDC_INTR_DISABLE,
            .duty       = 0,
            .hpoint     = 0,
            .gpio_num   = motors[i].pin_fwd,
            .channel    = motors[i].ch_fwd,
        };
        ESP_ERROR_CHECK(ledc_channel_config(&c));
        c.gpio_num = motors[i].pin_rev;
        c.channel  = motors[i].ch_rev;
        ESP_ERROR_CHECK(ledc_channel_config(&c));
    }
    ESP_LOGI(TAG, "motors init done: 8x LEDC(LOW_SPEED) ch0-7, 25kHz, 10bit");
    ESP_LOGI(TAG, "  M1 fwd=GPIO%d rev=GPIO%d | M2 fwd=GPIO%d rev=GPIO%d",
             M1B_GPIO, M1A_GPIO, M2B_GPIO, M2A_GPIO);
    ESP_LOGI(TAG, "  M3 fwd=GPIO%d rev=GPIO%d | M4 fwd=GPIO%d rev=GPIO%d",
             M3A_GPIO, M3B_GPIO, M4A_GPIO, M4B_GPIO);
}

/* duty: -1023..1023（正=正转，负=反转，0=coast）*/
static void motor_set(int idx, int duty)
{
    if (duty > MOTOR_DUTY_MAX)  duty = MOTOR_DUTY_MAX;
    if (duty < -MOTOR_DUTY_MAX) duty = -MOTOR_DUTY_MAX;

    motor_t *m = &motors[idx];
    uint32_t d_fwd = 0, d_rev = 0;
    if (duty > 0)      { d_fwd = (uint32_t)duty; }
    else if (duty < 0) { d_rev = (uint32_t)(-duty); }

    ledc_set_duty(LEDC_MODE, m->ch_fwd, d_fwd);
    ledc_set_duty(LEDC_MODE, m->ch_rev, d_rev);
    ledc_update_duty(LEDC_MODE, m->ch_fwd);
    ledc_update_duty(LEDC_MODE, m->ch_rev);
}

static void motors_stop_all(void) { for (int i = 0; i < 4; i++) motor_set(i, 0); }

/* ==================== 编码器（PCNT）==================== */
static pcnt_unit_handle_t pcnt_units[4];
static pcnt_channel_handle_t pcnt_chans[4][2];

static void encoders_init(void)
{
    /* ⚠️ 右侧（H3/H4）的 A/B 必须【对调】——对齐 RacingTask 参考源码
     * 参考 encoder.c：M1/M2 用 (edge=HxA, level=HxB)，而 M3/M4 用
     * (edge=HxB, level=HxA)，即右侧在 PCNT 解码层面反相。
     * 原因：左右电机镜像安装，车前进时两侧电机轴转向相反，编码器读数
     *       天然一正一负。实测（v5 诊断版，手转轮子实录）：
     *         同一行进方向下 ENC_L1/L2 为正、ENC_R1/R2 为负 —— 与镜像一致。
     * 若不补偿，odom 会把"直行"算成"原地打转"：
     *   ds = (ds_l + ds_r)/2 → 正负抵消 ≈ 0；dtheta = (ds_r - ds_l)/L → 巨大。
     */
    const int ea[4] = { H1A_GPIO, H2A_GPIO, H3B_GPIO, H4B_GPIO };  /* 右侧 A/B 对调 */
    const int eb[4] = { H1B_GPIO, H2B_GPIO, H3A_GPIO, H4A_GPIO };

    for (int i = 0; i < 4; i++) {
        /* accum_count：计数跨上/下限继续累积（对齐参考 encoder.c）*/
        pcnt_unit_config_t ucfg = { .high_limit = 30000, .low_limit = -30000,
                                    .flags.accum_count = true };
        ESP_ERROR_CHECK(pcnt_new_unit(&ucfg, &pcnt_units[i]));

        pcnt_glitch_filter_config_t fcfg = { .max_glitch_ns = 1000 };
        ESP_ERROR_CHECK(pcnt_unit_set_glitch_filter(pcnt_units[i], &fcfg));

        pcnt_channel_handle_t ca = NULL, cb = NULL;
        pcnt_chan_config_t ccfg_a = { .edge_gpio_num = ea[i], .level_gpio_num = eb[i] };
        pcnt_chan_config_t ccfg_b = { .edge_gpio_num = eb[i], .level_gpio_num = ea[i] };
        ESP_ERROR_CHECK(pcnt_new_channel(pcnt_units[i], &ccfg_a, &ca));
        ESP_ERROR_CHECK(pcnt_new_channel(pcnt_units[i], &ccfg_b, &cb));

        ESP_ERROR_CHECK(pcnt_channel_set_edge_action(ca,
            PCNT_CHANNEL_EDGE_ACTION_DECREASE, PCNT_CHANNEL_EDGE_ACTION_INCREASE));
        ESP_ERROR_CHECK(pcnt_channel_set_level_action(ca,
            PCNT_CHANNEL_LEVEL_ACTION_KEEP, PCNT_CHANNEL_LEVEL_ACTION_INVERSE));
        ESP_ERROR_CHECK(pcnt_channel_set_edge_action(cb,
            PCNT_CHANNEL_EDGE_ACTION_INCREASE, PCNT_CHANNEL_EDGE_ACTION_DECREASE));
        ESP_ERROR_CHECK(pcnt_channel_set_level_action(cb,
            PCNT_CHANNEL_LEVEL_ACTION_KEEP, PCNT_CHANNEL_LEVEL_ACTION_INVERSE));

        pcnt_chans[i][0] = ca; pcnt_chans[i][1] = cb;
        ESP_ERROR_CHECK(pcnt_unit_enable(pcnt_units[i]));
        ESP_ERROR_CHECK(pcnt_unit_clear_count(pcnt_units[i]));
        ESP_ERROR_CHECK(pcnt_unit_start(pcnt_units[i]));
    }
}

/* 读并清零某编码器计数（增量） */
static int enc_read_delta(int idx)
{
    int v = 0;
    pcnt_unit_get_count(pcnt_units[idx], &v);
    pcnt_unit_clear_count(pcnt_units[idx]);
    return v;
}

/* ==================== 轮速闭环（参考 RacingTask motor.c Motor_Task）====================
 * 增量式 PID（kp=1.0 ki=0.2 kd=0.2，10ms 周期）：读编码器增量（脉冲/10ms）→
 * 误差(目标脉冲-实测脉冲) → 输出 PWM ticks（±200）→ 叠加死区 200 ticks → 10bit duty。
 * 这替代了原来的开环 speed_to_duty 映射（旧版 C1 速度增益 4× 问题由此消除）。
 */
static volatile float g_target_speed[4] = {0};    /* m/s */
static float g_pid_target_pulse[4] = {0};         /* 每 10ms 目标脉冲数 */
static float g_pid_out[4] = {0};                  /* 增量式 PID 上次输出 ±PWM_TICK_ACTIVE */
static float g_pid_e1[4] = {0}, g_pid_e2[4] = {0};
static volatile bool g_pid_enable = false;
static float g_read_speed[4] = {0};               /* 实测轮速 m/s */

/* ticks: RacingTask 的 PWM ticks（±400，含死区 200）→ 换算成 10bit duty (±1023) */
static void motor_set_ticks(int idx, int ticks)
{
    if (ticks > PWM_TICK_MAX)  ticks = PWM_TICK_MAX;
    if (ticks < -PWM_TICK_MAX) ticks = -PWM_TICK_MAX;
    int duty = (labs(ticks) * MOTOR_DUTY_MAX + PWM_TICK_MAX / 2) / PWM_TICK_MAX;
    motor_set(idx, ticks > 0 ? duty : (ticks < 0 ? -duty : 0));
}

static void motor_pid_stop(void)
{
    g_pid_enable = false;
    for (int i = 0; i < 4; i++) {
        g_target_speed[i] = 0;
        g_pid_target_pulse[i] = 0;
        g_pid_out[i] = 0;
        g_pid_e1[i] = 0;
        g_pid_e2[i] = 0;
    }
    motors_stop_all();
}

/* 设置四轮目标速度 (m/s)，对齐 RacingTask Motor_Set_Speed（限幅 + 换算成每周期脉冲数）*/
static void motor_set_speed_mps(float s1, float s2, float s3, float s4)
{
    float s[4] = {s1, s2, s3, s4};
    for (int i = 0; i < 4; i++) {
        if (s[i] >  MOTOR_MAX_SPEED) s[i] =  MOTOR_MAX_SPEED;
        if (s[i] < -MOTOR_MAX_SPEED) s[i] = -MOTOR_MAX_SPEED;
        g_target_speed[i] = s[i];
        g_pid_target_pulse[i] = s[i] / PULSE_TO_MPS;
    }
    g_pid_enable = true;
}

/* ==================== 开机自检（不依赖 micro-ROS）==================== */
#if MOTOR_SELFTEST
static void motor_selftest(void)
{
    ESP_LOGW(TAG, "========== 电机/编码器自检（5s 后开始，车轮会转动！）==========");
    vTaskDelay(pdMS_TO_TICKS(3000));

    const int TEST_DUTY = (int)(MOTOR_DUTY_MAX * 0.85f);   /* 85% */
    int fwd[4], rev[4];

    /* 先把 4 个编码器清零 */
    for (int i = 0; i < 4; i++) enc_read_delta(i);

    /* —— 静置基线：电机完全不驱动，测 2s ——
     * 若这里就出现脉冲，说明有人在用手转动车轮/移动车身，
     * 那么后面的"电机测试"结果全部不可信（会把人的手误判成电机在转）。
     * 基线必须为 0，测试才有效。 */
    vTaskDelay(pdMS_TO_TICKS(2000));
    int base[4];
    for (int i = 0; i < 4; i++) base[i] = enc_read_delta(i);
    ESP_LOGI(TAG, "[静置基线] 电机未驱动 2s -> 编码器 %+d %+d %+d %+d",
             base[0], base[1], base[2], base[3]);
    if (abs(base[0]) + abs(base[1]) + abs(base[2]) + abs(base[3]) > 5) {
        ESP_LOGE(TAG, "  ★ 基线非零 → 有人在转动车轮/移动车身！");
        ESP_LOGE(TAG, "     本次自检的电机结论【不可信】，请勿碰车后重新上电再测");
    } else {
        ESP_LOGI(TAG, "  ✓ 基线为 0：无人干扰，本次自检有效");
    }

    for (int i = 0; i < 4; i++) {
        /* —— 正转 —— */
        enc_read_delta(i);
        motor_set(i, TEST_DUTY);
        vTaskDelay(pdMS_TO_TICKS(800));
        motor_set(i, 0);
        vTaskDelay(pdMS_TO_TICKS(300));
        fwd[i] = enc_read_delta(i);

        /* —— 反转 —— */
        motor_set(i, -TEST_DUTY);
        vTaskDelay(pdMS_TO_TICKS(800));
        motor_set(i, 0);
        vTaskDelay(pdMS_TO_TICKS(300));
        rev[i] = enc_read_delta(i);

        ESP_LOGI(TAG, "[%s] 正转 duty=%+d -> 编码器 %+5d | 反转 duty=%+d -> 编码器 %+5d",
                 MOTOR_NAME[i], TEST_DUTY, fwd[i], -TEST_DUTY, rev[i]);
    }

    ESP_LOGI(TAG, "---------- 自检判定 ----------");
    int dead = 0;
    for (int i = 0; i < 4; i++) {
        if (abs(fwd[i]) <= 10 && abs(rev[i]) <= 10) {
            ESP_LOGE(TAG, "  [%s] 完全不转(编码器无脉冲) → 该路: 驱动板输出/接线/电机",
                     MOTOR_NAME[i]);
            dead++;
        } else if (abs(fwd[i]) <= 10 || abs(rev[i]) <= 10) {
            ESP_LOGE(TAG, "  [%s] 只有一个方向转 → 该路 H 桥有一路输入没接/没输出",
                     MOTOR_NAME[i]);
        } else if (fwd[i] < 0 && rev[i] > 0) {
            ESP_LOGW(TAG, "  [%s] 转但方向相反 → 交换 pin_fwd/pin_rev", MOTOR_NAME[i]);
        } else {
            ESP_LOGI(TAG, "  [%s] ✓ 正反转都正常（编码器也正常）", MOTOR_NAME[i]);
        }
    }
    if (dead == 4) {
        ESP_LOGE(TAG, "  ★ 四路全死 → 共用资源问题：驱动板 VM 供电 / STBY(使能)脚 / 共地 / 电池");
    }
    ESP_LOGI(TAG, "==========================================");
}
#endif  /* MOTOR_SELFTEST */

/* 死区扫描：直接测出「能转起来的最小占空比」—— 7.4V 下的关键物理常数 */
#if MOTOR_DEADZONE_SWEEP
static void motor_deadzone_sweep(void)
{
    ESP_LOGI(TAG, "===== 死区扫描（M1，每档 0.7s）：找最小可转占空比 =====");
    int first_pct = -1;
    for (int pct = 20; pct <= 100; pct += 10) {
        int duty = MOTOR_DUTY_MAX * pct / 100;
        enc_read_delta(0);
        motor_set(0, duty);
        vTaskDelay(pdMS_TO_TICKS(700));
        motor_set(0, 0);
        vTaskDelay(pdMS_TO_TICKS(200));
        int d = enc_read_delta(0);
        ESP_LOGI(TAG, "  %3d%% (duty=%4d) -> 编码器 %+5d", pct, duty, d);
        if (d > 10 && first_pct < 0) first_pct = pct;
    }
    if (first_pct > 0) {
        int rec = MOTOR_DUTY_MAX * first_pct / 100;
        ESP_LOGI(TAG, "  ★ 实测起始占空比 ≈ %d%% → 建议 MOTOR_DUTY_MIN = %d"
                      "（当前 512 = 50%%）", first_pct, rec);
        ESP_LOGI(TAG, "    回填理由：电池 7.4V 下 50%% 仅 3.7V，可能低于电机启动电压");
    } else {
        ESP_LOGE(TAG, "  ★ 100%% 占空比都测不到脉冲 → 电机侧完全无响应，先查硬件供电/使能");
    }
    ESP_LOGI(TAG, "==========================================");
}
#endif  /* MOTOR_DEADZONE_SWEEP */

#if PIN_TEST
/* 引脚翻转测试：8 个电机脚每 1s 翻转一次，用万用表量电平（证明 MCU→引脚通） */
static void pin_toggle_test(void)
{
    ESP_LOGW(TAG, "===== 引脚翻转测试（PIN_TEST=1）：8 脚每 1s 翻转 =====");
    const int pins[8] = { M1A_GPIO, M1B_GPIO, M2A_GPIO, M2B_GPIO,
                          M3A_GPIO, M3B_GPIO, M4A_GPIO, M4B_GPIO };
    for (int i = 0; i < 8; i++) {
        gpio_config_t io = { .pin_bit_mask = (1ULL << pins[i]),
                             .mode = GPIO_MODE_OUTPUT,
                             .pull_up_en = GPIO_PULLUP_DISABLE,
                             .pull_down_en = GPIO_PULLDOWN_DISABLE,
                             .intr_type = GPIO_INTR_DISABLE };
        gpio_config(&io);
    }
    int lvl = 0;
    while (1) {
        lvl = !lvl;
        for (int i = 0; i < 8; i++) gpio_set_level(pins[i], lvl);
        ESP_LOGI(TAG, "引脚电平 = %d  (M1A=%d M1B=%d M2A=%d M2B=%d M3A=%d M3B=%d M4A=%d M4B=%d)",
                 lvl, M1A_GPIO, M1B_GPIO, M2A_GPIO, M2B_GPIO,
                 M3A_GPIO, M3B_GPIO, M4A_GPIO, M4B_GPIO);
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
}
#endif

/* ==================== 差速运动学 & 里程计（10ms 控制任务更新） ==================== */
static float odom_x = 0, odom_y = 0, odom_th = 0;
static portMUX_TYPE g_odom_mux = portMUX_INITIALIZER_UNLOCKED;

/* 逐路编码器原始计数（诊断用，经 /imu 未用字段发布）*/
static int g_enc_raw[4] = {0, 0, 0, 0};

/* 差速逆解 → 左右轮目标速度（左 M1/M2，右 M3/M4）；零指令时滑行停止 */
static void set_wheel_speeds(float v_left, float v_right)
{
    if (fabsf(v_left) < 0.001f && fabsf(v_right) < 0.001f) {
        motor_pid_stop();
        return;
    }
    motor_set_speed_mps(v_left, v_left, v_right, v_right);
}

/* 10ms 轮速闭环 + 编码器里程计任务（对齐 RacingTask Motor_Task；核心1、优先级10） */
static void motor_control_task(void *arg)
{
    (void)arg;
    TickType_t last_wake = xTaskGetTickCount();
    while (1) {
        vTaskDelayUntil(&last_wake, pdMS_TO_TICKS(MOTOR_PID_PERIOD_MS));

        int delta[4];
        for (int i = 0; i < 4; i++) delta[i] = enc_read_delta(i);

        /* ---- 增量式 PID（对齐 RacingTask pid_ctrl.c PID_CAL_TYPE_INCREMENTAL）---- */
        bool enable = g_pid_enable;
        for (int i = 0; i < 4; i++) {
            float real_pulse = (float)delta[i];
            g_read_speed[i] = real_pulse * PULSE_TO_MPS;
            if (!enable) continue;

            float err = g_pid_target_pulse[i] - real_pulse;
            float out = (err - g_pid_e1[i]) * MOTOR_PID_KP
                      + (err - 2.0f * g_pid_e1[i] + g_pid_e2[i]) * MOTOR_PID_KD
                      + err * MOTOR_PID_KI
                      + g_pid_out[i];
            if (out >  PWM_TICK_ACTIVE) out =  PWM_TICK_ACTIVE;
            if (out < -PWM_TICK_ACTIVE) out = -PWM_TICK_ACTIVE;
            g_pid_e2[i] = g_pid_e1[i];
            g_pid_e1[i] = err;
            g_pid_out[i] = out;

            /* 对齐 RacingTask：先 (int) 截断（|u|<1 → 0 = 滑行），再叠加 ±200 ticks 死区 */
            int u = (int)out;
            int ticks = 0;
            if (u > 0)      ticks = u + PWM_TICK_DEAD_ZONE;
            else if (u < 0) ticks = u - PWM_TICK_DEAD_ZONE;
            motor_set_ticks(i, ticks);
        }

        /* ---- 编码器里程计：左=(M1+M2)/2，右=(M3+M4)/2 ---- */
        float pulses_l = (float)(delta[ENC_L1] + delta[ENC_L2]) * 0.5f;
        float pulses_r = (float)(delta[ENC_R1] + delta[ENC_R2]) * 0.5f;
        float ds_l = pulses_l * ENCODER_M_PER_PULSE;
        float ds_r = pulses_r * ENCODER_M_PER_PULSE;
        float ds     = (ds_l + ds_r) * 0.5f;
        float dtheta = (ds_r - ds_l) / CAR_WHEEL_BASE;

        taskENTER_CRITICAL(&g_odom_mux);
        odom_th += dtheta;
        odom_x  += ds * cosf(odom_th);
        odom_y  += ds * sinf(odom_th);
        for (int i = 0; i < 4; i++) g_enc_raw[i] += delta[i];
        taskEXIT_CRITICAL(&g_odom_mux);
    }
}

/* ==================== micro-ROS ==================== */
#define RCCHECK(fn) { rcl_ret_t temp_rc = fn; if((temp_rc != RCL_RET_OK)){ESP_LOGE("RCCHECK","Failed %d: %d. Aborting.",__LINE__,(int)temp_rc);vTaskDelete(NULL);}}
#define RCSOFTCHECK(fn) { rcl_ret_t temp_rc = fn; if((temp_rc != RCL_RET_OK)){ESP_LOGW("RCSOFTCHECK","line %d: %d. Continuing.",__LINE__,(int)temp_rc);}}

rcl_publisher_t odom_pub, imu_pub;
rcl_subscription_t cmd_sub;
geometry_msgs__msg__Twist   cmd;
nav_msgs__msg__Odometry     odom;
sensor_msgs__msg__Imu       imu;

static float cmd_vx = 0, cmd_wz = 0;
static volatile int g_pub_fail = 0;

/* ---- 逐路编码器原始计数（诊断用，不参与里程计）----
 * /enc_raw 是 Twist，字段映射（每 100ms 一帧的增量脉冲数）：
 *   linear.x  = ENC_L1 (H1, GPIO6/7)   左前
 *   linear.y  = ENC_L2 (H2, GPIO47/48) 左后
 *   linear.z  = ENC_R1 (H3, GPIO11/12) 右前
 *   angular.x = ENC_R2 (H4, GPIO1/2)   右后
 * 用途：手转某一个轮子，看哪一路在跳 → 一次测清「哪路编码器接的是哪个轮子」，
 *       不依赖"你说你转的是哪个轮子"这种标注。
 */
static int g_ping_tick       = 0;
static int g_ping_fail       = 0;
static volatile bool g_link_lost = false;   /* 主动 ping 判定断线 */
static int g_first_cmd_logged = 0;   /* 只打印一次，避免占用 micro-ROS 的 UART */

static void cmd_callback(const void * msgin)
{
    const geometry_msgs__msg__Twist *t = (const geometry_msgs__msg__Twist*) msgin;
    cmd_vx = t->linear.x;
    cmd_wz = t->angular.z;
}

/* 50Hz 控制+发布循环 */
static void timer_callback(rcl_timer_t * timer, int64_t last_call_time)
{
    RCLC_UNUSED(last_call_time);
    if (timer == NULL) return;

    if (cmd_vx >  MAX_LINEAR_SPEED)  cmd_vx =  MAX_LINEAR_SPEED;
    if (cmd_vx < -MAX_LINEAR_SPEED)  cmd_vx = -MAX_LINEAR_SPEED;
    if (cmd_wz >  MAX_ANGULAR_SPEED) cmd_wz =  MAX_ANGULAR_SPEED;
    if (cmd_wz < -MAX_ANGULAR_SPEED) cmd_wz = -MAX_ANGULAR_SPEED;

    float half = CAR_WHEEL_BASE * 0.5f;
    float v_l = cmd_vx - cmd_wz * half;
    float v_r = cmd_vx + cmd_wz * half;

    set_wheel_speeds(v_l, v_r);

    /* 首次收到非零指令时打印一次目标轮速 —— 证明控制链路走通 */
    if (!g_first_cmd_logged && (fabsf(cmd_vx) > 0.001f || fabsf(cmd_wz) > 0.001f)) {
        g_first_cmd_logged = 1;
        ESP_LOGI(TAG, "first cmd: vx=%.2f wz=%.2f -> wheel target L=%.3f R=%.3f m/s (PID closed-loop, 10ms)",
                 cmd_vx, cmd_wz, v_l, v_r);
    }

    /* 取 10ms 控制任务更新的里程计，并清掉本帧编码器诊断增量 */
    float ox, oy, oth;
    int enc_diag[4];
    taskENTER_CRITICAL(&g_odom_mux);
    ox = odom_x; oy = odom_y; oth = odom_th;
    memcpy(enc_diag, g_enc_raw, sizeof(enc_diag));
    memset(g_enc_raw, 0, sizeof(g_enc_raw));
    taskEXIT_CRITICAL(&g_odom_mux);

    int64_t us = esp_timer_get_time();
    odom.header.stamp.sec     = (int32_t)(us / 1000000);
    odom.header.stamp.nanosec = (uint32_t)((us % 1000000) * 1000);
    odom.pose.pose.position.x = ox;
    odom.pose.pose.position.y = oy;
    odom.pose.pose.position.z = 0.0f;
    odom.pose.pose.orientation.z = sinf(oth / 2.0f);
    odom.pose.pose.orientation.w = cosf(oth / 2.0f);
    odom.twist.twist.linear.x  = cmd_vx;
    odom.twist.twist.angular.z = cmd_wz;
    rcl_ret_t rc_odom = rcl_publish(&odom_pub, &odom, NULL);

    /* ---- 逐路编码器原始增量：借用 /imu 的未用字段（诊断用）----
     * 为什么不新增 publisher：实测新增第 3 个 publisher 会创建失败
     *   （agent 日志只出现 2 个 publisher，固件随即拆会话重试 → 话题一闪一闪）。
     *   两个 publisher 已把可用的输出流占满。
     * 字段映射（每帧 = 20ms 窗口的增量，累加即该路编码器的脉冲总数）：
     *   linear_acceleration.x = ENC_L1  H1 GPIO6/7   左前
     *   linear_acceleration.y = ENC_L2  H2 GPIO47/48 左后
     *   angular_velocity.x    = ENC_R1  H3 GPIO11/12 右前
     *   angular_velocity.y    = ENC_R2  H4 GPIO1/2   右后
     * 这样手转任意一个轮子就能看出是哪一路在跳，无需先知道左右。
     */
    imu.header.stamp = odom.header.stamp;
    imu.linear_acceleration.x = (double)enc_diag[0];
    imu.linear_acceleration.y = (double)enc_diag[1];
    imu.linear_acceleration.z = 9.81f;
    imu.angular_velocity.x = (double)enc_diag[2];
    imu.angular_velocity.y = (double)enc_diag[3];
    imu.angular_velocity.z = cmd_wz;
    imu.orientation.z = sinf(oth / 2.0f);
    imu.orientation.w = cosf(oth / 2.0f);
    rcl_ret_t rc_imu = rcl_publish(&imu_pub, &imu, NULL);

    /* ---- 断线检测（v5 修正）----
     * v4 靠 rcl_publish 返回值判定，但串口传输下"写 UART 本地永远成功"，
     * g_pub_fail 永不增长 → 板子抱着死会话不放：agent 重启后接不上，
     * 必须复位板子才能重连（现场实测：无 agent 时仍狂发 14kB/s XRCE）。
     * 改为主动 ping：每 500ms 一次、超时仅 5ms（本地串口往返 <1ms 够用），
     * 不会像 v1 的 100ms 阻塞 ping 那样打乱 20ms 的 /odom 周期。
     */
    if (++g_ping_tick >= 25) {                  /* 50Hz × 25 = 500ms */
        g_ping_tick = 0;
        if (rmw_uros_ping_agent(5, 1) != RMW_RET_OK) {
            if (++g_ping_fail >= 6) {           /* ≈3s 连续失败 → 断线 */
                g_ping_fail = 0;
                g_link_lost = true;
            }
        } else {
            g_ping_fail = 0;
        }
    }

    /* 保底：发布连续失败也判为断线 */
    if (rc_odom != RCL_RET_OK && rc_imu != RCL_RET_OK) {
        if (g_pub_fail < 100000) g_pub_fail++;
    } else {
        g_pub_fail = 0;
    }
}

/* 等 agent 就绪（agent 后启动也能自动连上） */
static bool wait_for_agent(rclc_support_t * support, rcl_allocator_t * allocator)
{
    while (true) {
        rcl_ret_t rc = rclc_support_init(support, 0, NULL, allocator);
        if (rc == RCL_RET_OK) {
            if (rmw_uros_ping_agent(1000, 3) == RMW_RET_OK) {
                ESP_LOGI(TAG, "micro-ROS agent connected");
                return true;
            }
            rclc_support_fini(support);
        }
        ESP_LOGW(TAG, "waiting for micro-ROS agent...");
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
}

static void micro_ros_task(void * arg)
{
    rcl_allocator_t allocator = rcl_get_default_allocator();

    while (true) {
        rclc_support_t support = {0};
        if (!wait_for_agent(&support, &allocator)) continue;

        rcl_node_t node = rcl_get_zero_initialized_node();
        if (rclc_node_init_default(&node, "s2_esp32", "", &support) != RCL_RET_OK) {
            rclc_support_fini(&support);
            vTaskDelay(pdMS_TO_TICKS(1000));
            continue;
        }

        bool ok = true;
        ok &= (rclc_publisher_init_default(&odom_pub, &node,
                ROSIDL_GET_MSG_TYPE_SUPPORT(nav_msgs, msg, Odometry), "/odom") == RCL_RET_OK);
        ok &= (rclc_publisher_init_best_effort(&imu_pub, &node,
                ROSIDL_GET_MSG_TYPE_SUPPORT(sensor_msgs, msg, Imu), "/imu") == RCL_RET_OK);
        ok &= (rclc_subscription_init_default(&cmd_sub, &node,
                ROSIDL_GET_MSG_TYPE_SUPPORT(geometry_msgs, msg, Twist), "/cmd_vel") == RCL_RET_OK);
        /* 注意：不要再加第 3 个 publisher —— 实测会创建失败并导致整个会话反复重建。
         * 编码器诊断数据已改走 /imu 的未用字段（见 timer_callback）。*/

        static char odom_frame[] = "odom";
        static char base_frame[] = "base_footprint";
        static char imu_frame[]  = "base_link";
        odom.header.frame_id.data = odom_frame; odom.header.frame_id.size = strlen(odom_frame); odom.header.frame_id.capacity = sizeof(odom_frame);
        odom.child_frame_id.data  = base_frame; odom.child_frame_id.size  = strlen(base_frame); odom.child_frame_id.capacity  = sizeof(base_frame);
        imu.header.frame_id.data  = imu_frame;  imu.header.frame_id.size  = strlen(imu_frame);  imu.header.frame_id.capacity  = sizeof(imu_frame);

        rcl_timer_t timer;
        ok &= (rclc_timer_init_default(&timer, &support, RCL_MS_TO_NS(20), timer_callback) == RCL_RET_OK); /* 50Hz */

        rclc_executor_t executor;
        ok &= (rclc_executor_init(&executor, &support.context, 2, &allocator) == RCL_RET_OK);
        ok &= (rclc_executor_add_timer(&executor, &timer) == RCL_RET_OK);
        ok &= (rclc_executor_add_subscription(&executor, &cmd_sub, &cmd, &cmd_callback, ON_NEW_DATA) == RCL_RET_OK);

        if (!ok) {
            ESP_LOGE(TAG, "entity creation failed, retrying...");
            motor_pid_stop();
            rcl_node_fini(&node); rclc_support_fini(&support);
            vTaskDelay(pdMS_TO_TICKS(1000));
            continue;
        }

        ESP_LOGI(TAG, "micro-ROS entities ready, spinning");

        g_pub_fail = 0;
        g_ping_fail = 0;
        g_link_lost = false;
        while (true) {
            rclc_executor_spin_some(&executor, RCL_MS_TO_NS(10));
            usleep(1000);
            if (g_link_lost || g_pub_fail > 250) {
                ESP_LOGW(TAG, "agent lost (%s), reconnecting...",
                         g_link_lost ? "ping failed" : "publish failed");
                motor_pid_stop();
                break;
            }
        }

        cmd_vx = 0; cmd_wz = 0;
        motor_pid_stop();
        rclc_executor_fini(&executor);
        rcl_publisher_fini(&odom_pub, &node);
        rcl_publisher_fini(&imu_pub, &node);
        rcl_subscription_fini(&cmd_sub, &node);
        rcl_node_fini(&node);
        rclc_support_fini(&support);
    }
}

void app_main(void)
{
    ESP_LOGI(TAG, "s2_esp32 (实车版 v5) 启动");

#if PIN_TEST
    /* 引脚翻转测试必须跑在 motors_init() 之前：
     * 一旦 motors_init() 把 8 个脚通过 GPIO 矩阵挂到 LEDC，
     * 再用 gpio_set_level 就驱动不了这些脚了，测试会假阴性。 */
    pin_toggle_test();          /* 不返回：只做引脚电平测试 */
#endif

    /* 硬件初始化 */
    motors_init();
    motors_stop_all();
    encoders_init();

#if MOTOR_SELFTEST
    motor_selftest();           /* 不依赖 agent：先把「MCU/驱动/接线」与「通信」分开 */
#endif
#if MOTOR_DEADZONE_SWEEP
    motor_deadzone_sweep();     /* 实测 7.4V 下的起始占空比 → 回填 MOTOR_DUTY_MIN */
#endif
    motors_stop_all();

    /* 10ms 轮速闭环 + 里程计任务（参考 RacingTask Motor_Task：核心1、优先级10） */
    xTaskCreatePinnedToCore(motor_control_task, "motor_ctrl", 6144, NULL, 10, NULL, 1);

    /* micro-ROS 走 UART0（GPIO43/44，接 CP210x） */
    static size_t uart_port = UART_NUM_0;

#if defined(RMW_UXRCE_TRANSPORT_CUSTOM)
    rmw_uros_set_custom_transport(
        true, (void *)&uart_port,
        esp32_serial_open, esp32_serial_close,
        esp32_serial_write, esp32_serial_read);
#else
#error micro-ROS transports misconfigured (need RMW_UXRCE_TRANSPORT=custom)
#endif

    xTaskCreate(micro_ros_task, "uros_task", CONFIG_MICRO_ROS_APP_STACK, NULL,
                CONFIG_MICRO_ROS_APP_TASK_PRIO, NULL);
}
