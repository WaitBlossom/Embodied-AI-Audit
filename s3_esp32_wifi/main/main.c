/*
 * s3_esp32_wifi — 实车（lab2 同款四电机底盘）的 WiFi micro-ROS 固件
 *
 * 硬件依据（实车为 lab2 同款四电机底盘；引脚/极性/编码器/闭环全部参考 S1 RacingTask）：
 *   - 主控 ESP32-S3-WROOM-1U-N4R2（4MB flash）
 *   - 电机 4 路（每路 2 个 GPIO 接 H 桥输入，LEDC 25kHz）：
 *       M1 左前 A=GPIO4,  B=GPIO5   （正转=B）   编码器 H1A=GPIO6,  H1B=GPIO7
 *       M2 左后 A=GPIO15, B=GPIO16  （正转=B）   编码器 H2A=GPIO47, H2B=GPIO48
 *       M3 右前 A=GPIO9,  B=GPIO10  （正转=A）   编码器 H3A=GPIO11, H3B=GPIO12（A/B 对调）
 *       M4 右后 A=GPIO13, B=GPIO14  （正转=A）   编码器 H4A=GPIO1,  H4B=GPIO2 （A/B 对调）
 *   - 状态灯 LED1=GPIO48, LED2=GPIO45；蜂鸣器 GPIO47；电池检测 GPIO3
 *   - 雷达接口 UART1: 只开 RX=GPIO18 <- 雷达 TX, 115200 8N1（X3 Pro 无 RX 针，UART1_TX 不分配引脚）
 *     GPIO17 = 雷达 M_CTR，MCPWM 10kHz PWM 调速（LIDAR_MCTR_DUTY_PCT，默认 20% 降转速）
 *   - 图传模块接口 UART2: TX=GPIO36, RX=GPIO35（本固件未用）
 *   - 雷达型号 YDLIDAR X3 Pro（三角雷达，4 针: VCC/TX/GND/M_CTR，TX 单向 115200 8N1，上电即连续输出）
 *
 * 通信：WiFi STA（UDP micro-ROS 传输），agent 10.197.238.59:9999，domain 20，
 *       发布 /odom(50Hz) /imu(best_effort) /scan(10Hz)，订阅 /cmd_vel。
 *
 * ⚠️ 说明：
 *   - 速度控制参考 RacingTask：10ms 增量式 PID（kp=1.0 ki=0.2 kd=0.2）轮速闭环，
 *     目标单位 m/s，死区 200/400 ticks（= 10bit LEDC 512/1023，即 50% 满量程）；
 *     不再用 CAR_BASE_SPEED 做开环满量程映射（旧版 4× 速度增益问题由此消失）。
 *   - 轮距 0.31 m（RacingTask/lab2 图纸值，lab2 实测 ≈0.30）；轮周长 204.2 mm / 1040 脉冲每圈 同 RacingTask motor.h。
 *   - 官方固件在电池 <6.5V 时会拒绝初始化；本自制固件不做电池检查，USB 供电即可跑通
 *     WiFi 与传感器，但驱动电机必须接 12V 电池。
 *   - IMU 仍为占位（未实现 QMI8658B 驱动），仅由里程计推算航向。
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
#include "driver/mcpwm_prelude.h"

#include "esp_wifi.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "nvs_flash.h"
#include <uros_network_interfaces.h>
#include <rmw_microros/timing.h>

#include <rcl/error_handling.h>
#include <rcl/rcl.h>
#include <rclc/executor.h>
#include <rclc/rclc.h>
#include <rmw_microros/rmw_microros.h>
#include <geometry_msgs/msg/twist.h>
#include <nav_msgs/msg/odometry.h>
#include <sensor_msgs/msg/imu.h>
#include <sensor_msgs/msg/laser_scan.h>

static const char *TAG = "S3";

/* ==================== 小车参数（参考 RacingTask，lab2 四电机底盘） ==================== */
#define PI                              (3.14159265358979f)

/* 轮距：2026-12-26 第三轮标定（雷达镜像修复后 exp_rot_sign.py 激光实测真实转角）：
 *   odom角/激光实测角 = 0.9766 (wz0.5 1.5s) / 0.9820 (wz0.5 3s) / 0.9731 (wz0.4 3s)，均值 0.9772
 *   → odom 转角偏小 ~2.3%：CAR_WHEEL_BASE = 0.2987 × 0.9772 = 0.2919 m
 *   （此前 2026-12-25 人工量角标定 0.2987 误差较大，已由激光实测替代） */
#define CAR_WHEEL_BASE                  (0.2919f)

/* 编码器脉冲转距离系数（同 RacingTask motor.h）
 * 2026-12-25 两轮实测标定：
 *   第1轮 k=0.848/0.874=0.9701 → 204.2→198.1 mm
 *   第2轮 k=0.855/0.864=0.9899 → 198.1→196.1 mm（RacingTask 原值 204.2） */
#define MOTOR_WHEEL_CIRCLE              (196.1f)    /* mm（标定值；原 204.2，轮径 65mm） */
#define MOTOR_ENCODER_CIRCLE            (1040.0f)   /* 13线 × 减速比20 × 4倍频（未变） */
#define ENCODER_MM_PER_PULSE            (MOTOR_WHEEL_CIRCLE / MOTOR_ENCODER_CIRCLE)
#define ENCODER_M_PER_PULSE             (ENCODER_MM_PER_PULSE / 1000.0f)

#define MAX_LINEAR_SPEED                (1.0f)      /* m/s（RacingTask MOTOR_MAX_SPEED） */
#define MAX_ANGULAR_SPEED               (2.0f)      /* rad/s */

/* ---- 轮速闭环（参考 RacingTask motor.c / motor.h / pwm_motor.h）---- */
#define MOTOR_PID_PERIOD_MS             (10)        /* RacingTask MOTOR_PID_PERIOD */
#define MOTOR_MAX_SPEED                 (1.0f)      /* RacingTask MOTOR_MAX_SPEED */
#define MOTOR_PID_KP                    (1.0f)      /* RacingTask motor.c 实参 */
#define MOTOR_PID_KI                    (0.2f)
#define MOTOR_PID_KD                    (0.2f)
#define PWM_TICK_MAX                    (400)       /* RacingTask 10MHz / 25kHz */
#define PWM_TICK_DEAD_ZONE              (200)       /* RacingTask PWM_MOTOR_DEAD_ZONE = 50% 满量程 */
#define PWM_TICK_ACTIVE                 (PWM_TICK_MAX - PWM_TICK_DEAD_ZONE)  /* PID 输出上限 200 */
#define LEDC_DUTY_MAX                   (1023)      /* 10bit LEDC 满量程 */
/* 每 10ms 一个编码器脉冲对应的线速度 (m/s) */
#define PULSE_TO_MPS                    (ENCODER_M_PER_PULSE / (MOTOR_PID_PERIOD_MS / 1000.0f))

/* ==================== 引脚定义（对齐 RacingTask / lab2/firmware 四电机） ==================== */
#define M1A_GPIO    4       /* M1 左前 */
#define M1B_GPIO    5
#define M2A_GPIO    15      /* M2 左后 */
#define M2B_GPIO    16
#define M3A_GPIO    9       /* M3 右前 */
#define M3B_GPIO    10
#define M4A_GPIO    13      /* M4 右后 */
#define M4B_GPIO    14

#define H1A_GPIO    6       /* 左前编码器 */
#define H1B_GPIO    7
#define H2A_GPIO    47      /* 左后编码器 */
#define H2B_GPIO    48
#define H3A_GPIO    11      /* 右前编码器 */
#define H3B_GPIO    12
#define H4A_GPIO    1       /* 右后编码器 */
#define H4B_GPIO    2

#define MOTOR_L1    0       /* M1 左前 */
#define MOTOR_L2    1       /* M2 左后 */
#define MOTOR_R1    2       /* M3 右前 */
#define MOTOR_R2    3       /* M4 右后 */

/* ==================== 电机（LEDC ×8，语义对齐 RacingTask bdc_motor / lab2） ====================
 * 每个电机两个脚都接驱动板逻辑输入（参考 pwm_motor.c + bdc_motor_mcpwm_impl.c）：
 *     forward : 正转脚 = PWM，反转脚 = 0
 *     reverse : 正转脚 = 0，  反转脚 = PWM
 *     coast   : 两脚都 = 0
 * 正转脚 = RacingTask 的 pwma 脚：M1/M2 为 B 脚，M3/M4 为 A 脚（左右镜像安装）。
 * PWM 25kHz，满量程 400 ticks、死区 200 ticks → 按比例换算到 10bit LEDC (0..1023)。
 */
#define LEDC_MODE       LEDC_LOW_SPEED_MODE
#define LEDC_TIMER      LEDC_TIMER_0
#define LEDC_FREQ_HZ    25000
#define LEDC_RES        LEDC_TIMER_10_BIT

typedef struct {
    int pin_fwd;
    int pin_rev;
    ledc_channel_t ch_fwd;
    ledc_channel_t ch_rev;
} motor_t;

static motor_t motors[4] = {
    { M1B_GPIO, M1A_GPIO, LEDC_CHANNEL_0, LEDC_CHANNEL_1 },   /* M1 左前 */
    { M2B_GPIO, M2A_GPIO, LEDC_CHANNEL_2, LEDC_CHANNEL_3 },   /* M2 左后 */
    { M3A_GPIO, M3B_GPIO, LEDC_CHANNEL_4, LEDC_CHANNEL_5 },   /* M3 右前 */
    { M4A_GPIO, M4B_GPIO, LEDC_CHANNEL_6, LEDC_CHANNEL_7 },   /* M4 右后 */
};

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
    ESP_LOGI(TAG, "motors init done: 4 motors x 2 LEDC ch0-7, 25kHz, 10bit");
    ESP_LOGI(TAG, "  M1 fwd=GPIO%d rev=GPIO%d | M2 fwd=GPIO%d rev=GPIO%d",
             M1B_GPIO, M1A_GPIO, M2B_GPIO, M2A_GPIO);
    ESP_LOGI(TAG, "  M3 fwd=GPIO%d rev=GPIO%d | M4 fwd=GPIO%d rev=GPIO%d",
             M3A_GPIO, M3B_GPIO, M4A_GPIO, M4B_GPIO);
}

static void motor_set(int idx, int duty)
{
    if (duty > LEDC_DUTY_MAX)  duty = LEDC_DUTY_MAX;
    if (duty < -LEDC_DUTY_MAX) duty = -LEDC_DUTY_MAX;

    motor_t *m = &motors[idx];
    uint32_t d_fwd = 0, d_rev = 0;
    if (duty > 0)      { d_fwd = (uint32_t)duty; }
    else if (duty < 0) { d_rev = (uint32_t)(-duty); }

    ledc_set_duty(LEDC_MODE, m->ch_fwd, d_fwd);
    ledc_set_duty(LEDC_MODE, m->ch_rev, d_rev);
    ledc_update_duty(LEDC_MODE, m->ch_fwd);
    ledc_update_duty(LEDC_MODE, m->ch_rev);
}

/* ticks: RacingTask 的 PWM ticks（±400，含死区 200）→ 换算成 10bit duty (±1023) */
static void motor_set_ticks(int idx, int ticks)
{
    if (ticks > PWM_TICK_MAX)  ticks = PWM_TICK_MAX;
    if (ticks < -PWM_TICK_MAX) ticks = -PWM_TICK_MAX;
    int duty = (labs(ticks) * LEDC_DUTY_MAX + PWM_TICK_MAX / 2) / PWM_TICK_MAX;
    motor_set(idx, ticks > 0 ? duty : (ticks < 0 ? -duty : 0));
}

/* ==================== 编码器（PCNT ×4） ==================== */
static pcnt_unit_handle_t pcnt_units[4];
static pcnt_channel_handle_t pcnt_chans[4][2];

static void encoders_init(void)
{
    /* 右侧（H3/H4）A/B 对调 —— 对齐 RacingTask encoder.c：M1/M2 用 (edge=HxA, level=HxB)，
     * M3/M4 用 (edge=HxB, level=HxA)。左右电机镜像安装，车前进时两侧编码器天然一正一负。 */
    const int ea[4] = { H1A_GPIO, H2A_GPIO, H3B_GPIO, H4B_GPIO };
    const int eb[4] = { H1B_GPIO, H2B_GPIO, H3A_GPIO, H4A_GPIO };

    for (int i = 0; i < 4; i++) {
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

        pcnt_chans[i][0] = ca;
        pcnt_chans[i][1] = cb;
        ESP_ERROR_CHECK(pcnt_unit_enable(pcnt_units[i]));
        ESP_ERROR_CHECK(pcnt_unit_clear_count(pcnt_units[i]));
        ESP_ERROR_CHECK(pcnt_unit_start(pcnt_units[i]));
    }
    ESP_LOGI(TAG, "encoders init done: H1(%d/%d) H2(%d/%d) H3(%d/%d) H4(%d/%d)",
             H1A_GPIO, H1B_GPIO, H2A_GPIO, H2B_GPIO, H3A_GPIO, H3B_GPIO, H4A_GPIO, H4B_GPIO);
}

static int enc_read_delta(int idx)
{
    int v = 0;
    pcnt_unit_get_count(pcnt_units[idx], &v);
    pcnt_unit_clear_count(pcnt_units[idx]);
    return v;
}

/* ==================== 轮速闭环 + 里程计（参考 RacingTask motor.c Motor_Task） ==================== */
static volatile float g_target_speed[4] = {0};     /* m/s */
static float g_pid_target_pulse[4] = {0};          /* 每 10ms 目标脉冲数 */
static float g_pid_out[4] = {0};                   /* 增量式 PID 上次输出 ±PWM_TICK_ACTIVE */
static float g_pid_e1[4] = {0}, g_pid_e2[4] = {0};
static volatile bool g_pid_enable = false;
static float g_read_speed[4] = {0};                /* 实测轮速 m/s */

/* 里程计与逐路编码器累计（10ms 控制任务写，50Hz 发布任务读） */
static portMUX_TYPE g_odom_mux = portMUX_INITIALIZER_UNLOCKED;
static float odom_x = 0, odom_y = 0, odom_th = 0;
static int g_enc_raw[4] = {0, 0, 0, 0};

static void motors_stop_all(void)
{
    g_pid_enable = false;
    for (int i = 0; i < 4; i++) {
        g_target_speed[i] = 0;
        g_pid_target_pulse[i] = 0;
        g_pid_out[i] = 0;
        g_pid_e1[i] = 0;
        g_pid_e2[i] = 0;
        motor_set(i, 0);        /* coast */
    }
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

/* 差速逆解 → 左右轮目标速度（左 M1/M2，右 M3/M4）；零指令时滑行停止 */
static void set_wheel_speeds(float v_left, float v_right)
{
    if (fabsf(v_left) < 0.001f && fabsf(v_right) < 0.001f) {
        motors_stop_all();
        return;
    }
    motor_set_speed_mps(v_left, v_left, v_right, v_right);
}

/* 10ms 轮速闭环 + 编码器里程计任务（对齐 RacingTask Motor_Task 10ms 周期） */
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
        float pulses_l = (float)(delta[MOTOR_L1] + delta[MOTOR_L2]) * 0.5f;
        float pulses_r = (float)(delta[MOTOR_R1] + delta[MOTOR_R2]) * 0.5f;
        float ds_l = pulses_l * ENCODER_M_PER_PULSE;
        float ds_r = pulses_r * ENCODER_M_PER_PULSE;
        float ds   = (ds_l + ds_r) * 0.5f;
        float dth  = (ds_r - ds_l) / CAR_WHEEL_BASE;

        taskENTER_CRITICAL(&g_odom_mux);
        odom_th += dth;
        odom_x  += ds * cosf(odom_th);
        odom_y  += ds * sinf(odom_th);
        for (int i = 0; i < 4; i++) g_enc_raw[i] += delta[i];
        taskEXIT_CRITICAL(&g_odom_mux);
    }
}

/* ==================== YDLIDAR X3 Pro 雷达（UART1 GPIO18 RX, 115200 8N1） ====================
 * 实机为 X3 Pro（非 V2 文档里的 T-mini Plus）：
 *   4 针接口：VCC(5V) / TX(3.3V 单向输出) / GND / M_CTR(电机控制, 悬空或高=默认6Hz, 低=停)
 *   上电即按 115200 连续输出，无 RX 引脚（不需要也不能发启动命令）
 * 协议：0xAA 0x55 | CT|LSN | FSA(2) | LSA(2) | CS(2) | LSN x 2B(距离 raw)
 *   角度(deg) = ((FSA>>1)/64) + step*i + 二级修正
 *   距离(m)   = raw / 4000.0   （raw = 4 * mm）
 *   CS = 0xAA55 ^ (byte2|byte3<<8) ^ FSA ^ LSA ^ Σ(raw16)
 * 引脚分配（2026-12-20 链路打通后定型，与诊断固件 uart1_raw_diag v2 一致）：
 *   UART1 只分配 RX=GPIO18，TX 用 UART_PIN_NO_CHANGE 不占引脚；
 *   GPIO17 作独立 LEDC PWM 驱动雷达 M_CTR：10kHz、37% 占空比 ≈ 6Hz 扫描。
 */
#define LIDAR_UART_NUM      UART_NUM_1
#define LIDAR_MCTR_GPIO     17           /* 原 UART1_TX，现作 M_CTR PWM 输出 */
#define LIDAR_RX_GPIO       18
#define LIDAR_BAUD          115200
/* M_CTR（GPIO17）雷达转速控制：4 路电机占满 LEDC 8 个通道（CH0..7），
 * 改用空闲的 MCPWM 外设输出 10kHz PWM 调雷达转速（占空比越大越快，低=停转）。
 * 2026-12-25：用户反馈默认 6Hz 抖动太大 → 降占空比降转速（目标 ~3-4Hz）。
 * 若速度不合适，直接改 LIDAR_MCTR_DUTY_PCT 重新烧录。 */
#define LIDAR_MCTR_PWM_HZ   10000        /* M_CTR PWM 频率 */
#define LIDAR_MCTR_DUTY_PCT 12           /* 占空比 %：越小越慢；100=默认~10Hz；0=停转 */
#define LIDAR_BINS          361          /* [-pi, pi], 1 deg */
#define LIDAR_MAX_LSN       80
/* 噪点过滤（实车跑动时的孤立跳点）：一个点若在 ±2 格(±2°) 邻域内找不到距离相近的点，
 * 判为噪点并从 /scan 中去掉（串口日志里仍会打印 raw 的 noise 计数）。0=关闭过滤 */
#define LIDAR_NOISE_FILTER  1
#define LIDAR_NOISE_GAP     2            /* 邻域半径（格） */
#define LIDAR_NOISE_TOL(r)  (0.40f + 0.08f * (r))   /* 邻点距离容差 (m) */

static float g_lidar_bins[LIDAR_BINS];
static float g_lidar_ready[LIDAR_BINS];
static volatile bool g_lidar_have_scan = false;
static portMUX_TYPE g_lidar_mux = portMUX_INITIALIZER_UNLOCKED;
static volatile uint32_t g_lidar_ok_pkts = 0;
static volatile uint32_t g_lidar_cs_err = 0;
static volatile uint32_t g_lidar_rx_bytes = 0;

static void lidar_mctr_init(void)
{
    /* MCPWM 输出 10kHz PWM 到 GPIO17（M_CTR）调速：占空比↑转速↑ */
    mcpwm_timer_handle_t timer = NULL;
    mcpwm_oper_handle_t oper = NULL;
    mcpwm_cmpr_handle_t cmpr = NULL;
    mcpwm_gen_handle_t gen = NULL;
    const uint32_t res_hz = 1000000;                          /* 1MHz 计数 */
    const uint32_t period = res_hz / LIDAR_MCTR_PWM_HZ;       /* 10kHz → 100 ticks */

    mcpwm_timer_config_t tcfg = {
        .group_id = 0,
        .clk_src = MCPWM_TIMER_CLK_SRC_DEFAULT,
        .resolution_hz = res_hz,
        .count_mode = MCPWM_TIMER_COUNT_MODE_UP,
        .period_ticks = period,
    };
    ESP_ERROR_CHECK(mcpwm_new_timer(&tcfg, &timer));
    mcpwm_operator_config_t ocfg = { .group_id = 0 };
    ESP_ERROR_CHECK(mcpwm_new_operator(&ocfg, &oper));
    ESP_ERROR_CHECK(mcpwm_operator_connect_timer(oper, timer));
    mcpwm_comparator_config_t ccfg = { .flags.update_cmp_on_tez = true };
    ESP_ERROR_CHECK(mcpwm_new_comparator(oper, &ccfg, &cmpr));
    mcpwm_generator_config_t gcfg = { .gen_gpio_num = LIDAR_MCTR_GPIO };
    ESP_ERROR_CHECK(mcpwm_new_generator(oper, &gcfg, &gen));
    ESP_ERROR_CHECK(mcpwm_generator_set_action_on_timer_event(gen,
        MCPWM_GEN_TIMER_EVENT_ACTION(MCPWM_TIMER_DIRECTION_UP, MCPWM_TIMER_EVENT_EMPTY,
                                     MCPWM_GEN_ACTION_HIGH)));
    ESP_ERROR_CHECK(mcpwm_generator_set_action_on_compare_event(gen,
        MCPWM_GEN_COMPARE_EVENT_ACTION(MCPWM_TIMER_DIRECTION_UP, cmpr, MCPWM_GEN_ACTION_LOW)));
    uint32_t cmp_ticks = period * LIDAR_MCTR_DUTY_PCT / 100;
    ESP_ERROR_CHECK(mcpwm_comparator_set_compare_value(cmpr, cmp_ticks));
    ESP_ERROR_CHECK(mcpwm_timer_enable(timer));
    ESP_ERROR_CHECK(mcpwm_timer_start_stop(timer, MCPWM_TIMER_START_NO_STOP));
    ESP_LOGI(TAG, "lidar M_CTR PWM(MCPWM): GPIO%d %dHz duty=%d%% (%lu/%lu ticks)",
             LIDAR_MCTR_GPIO, LIDAR_MCTR_PWM_HZ, LIDAR_MCTR_DUTY_PCT,
             (unsigned long)cmp_ticks, (unsigned long)period);
}

static void lidar_uart_init(void)
{
    const uart_config_t cfg = {
        .baud_rate = LIDAR_BAUD,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    /* 顺序按 IDF 官方示例：param_config -> set_pin -> driver_install */
    ESP_ERROR_CHECK(uart_param_config(LIDAR_UART_NUM, &cfg));
    /* X3 Pro 为单向 TX，UART1_TX 不分配引脚；GPIO17 由 lidar_mctr_init 接管为普通 GPIO 输出 */
    ESP_ERROR_CHECK(uart_set_pin(LIDAR_UART_NUM, UART_PIN_NO_CHANGE, LIDAR_RX_GPIO,
                                 UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE));
    ESP_ERROR_CHECK(uart_driver_install(LIDAR_UART_NUM, 4096, 0, 0, NULL, 0));
    /* 打开 RX 内部上拉：若雷达 TX 为开漏/弱驱动，无上拉时可能一直读到 0 */
    gpio_set_pull_mode((gpio_num_t)LIDAR_RX_GPIO, GPIO_PULLUP_ONLY);
}

static void lidar_handle_packet(const uint8_t *pkt, int count)
{
    uint16_t fsa = (uint16_t)pkt[4] | ((uint16_t)pkt[5] << 8);
    uint16_t lsa = (uint16_t)pkt[6] | ((uint16_t)pkt[7] << 8);
    float sa = (float)(fsa >> 1) / 64.0f;
    float ea = (float)(lsa >> 1) / 64.0f;
    if (ea < sa) ea += 360.0f;
    float step = (count > 1) ? fabsf(ea - sa) / (float)(count - 1) : 0.0f;
    bool zero = (pkt[2] & 0x01) != 0;

    for (int i = 0; i < count; i++) {
        uint16_t raw = (uint16_t)pkt[10 + 2*i] | ((uint16_t)pkt[11 + 2*i] << 8);
        if (raw == 0) continue;
        float dm = (float)raw / 4.0f;                       /* mm */
        float range_m = (float)raw / 4000.0f;
        if (range_m < 0.05f || range_m > 12.0f) continue;

        float a = sa + step * (float)i;
        /* 三角雷达二级角度修正（Tmini 不做，X3 Pro 要做） */
        if (dm > 1.0f) {
            a += atanf((21.8f * (155.3f - dm)) / (155.3f * dm)) * 180.0f / PI;
        }
        if (a >= 360.0f) a -= 360.0f;
        if (a < 0.0f) a += 360.0f;

        /* 实车雷达角度方向与 ROS 逆时针约定左右镜像（2026-12-26 实测转向时扫描云
         * 与 odom 旋转方向相反；车左转扫到的东西出现在右侧）：绕车头轴翻转 a -> 360 - a。
         * 0°/180°（正前/正后）不变，左右互换，再按原 raw 0..360 -> ROS [-180,180] 入桶。 */
        a = 360.0f - a;
        if (a >= 360.0f) a -= 360.0f;

        /* raw 0..360 -> ROS [-180,180]，索引 idx = (raw>180 ? raw-180 : raw+180) */
        int deg = (int)ceilf(a);
        if (deg >= 360) deg -= 360;
        int idx = (deg > 180) ? (deg - 180) : (deg + 180);
        if (idx < 0) idx = 0;
        if (idx >= LIDAR_BINS) idx = LIDAR_BINS - 1;
        g_lidar_bins[idx] = range_m;
    }

    if (zero) {
        /* ---- 串口监听：每帧扫描统计（含原始噪点计数，过滤前统计）---- */
        static uint32_t scan_seq = 0;
        uint8_t iso[LIDAR_BINS];
        int valid = 0, noise = 0;
        float rmin = 999.0f, rmax = 0.0f;
        for (int i = 0; i < LIDAR_BINS; i++) {
            iso[i] = 0;
            float ri = g_lidar_bins[i];
            if (ri <= 0.0f) continue;
            valid++;
            if (ri < rmin) rmin = ri;
            if (ri > rmax) rmax = ri;
            bool support = false;
            for (int d = -LIDAR_NOISE_GAP; d <= LIDAR_NOISE_GAP && !support; d++) {
                if (d == 0) continue;
                int j = (i + d + LIDAR_BINS) % LIDAR_BINS;
                float rj = g_lidar_bins[j];
                if (rj > 0.0f && fabsf(rj - ri) <= LIDAR_NOISE_TOL(ri)) support = true;
            }
            if (!support) { iso[i] = 1; noise++; }
        }
        scan_seq++;
        ESP_LOGI(TAG, "scan#%lu valid=%d noise=%d min=%.2f max=%.2f ok=%lu bad=%lu",
                 (unsigned long)scan_seq, valid, noise, valid ? rmin : 0.0f, rmax,
                 (unsigned long)g_lidar_ok_pkts, (unsigned long)g_lidar_cs_err);
#if LIDAR_NOISE_FILTER
        for (int i = 0; i < LIDAR_BINS; i++) {
            if (iso[i]) g_lidar_bins[i] = 0.0f;     /* 去掉孤立噪点 */
        }
#endif
        taskENTER_CRITICAL(&g_lidar_mux);
        memcpy(g_lidar_ready, g_lidar_bins, sizeof(g_lidar_ready));
        memset(g_lidar_bins, 0, sizeof(g_lidar_bins));
        g_lidar_have_scan = true;
        taskEXIT_CRITICAL(&g_lidar_mux);
    }
    g_lidar_ok_pkts++;
}

static void lidar_task(void *arg)
{
    (void)arg;
    uint8_t hdr[10];
    static uint8_t pkt[10 + LIDAR_MAX_LSN * 2];
    enum { ST_H0, ST_H1, ST_HDR, ST_PAYLOAD } st = ST_H0;
    int hpos = 0, payload_len = 0, ppos = 0;
    uint8_t chunk[256];
    uint32_t last_log = 0;

    lidar_mctr_init();
    lidar_uart_init();
    /* 不发送启动命令：X3 Pro 无 RX，上电/有 M_CTR PWM 即自动按 115200 连续输出 */

    while (true) {
        int n = uart_read_bytes(LIDAR_UART_NUM, chunk, sizeof(chunk), pdMS_TO_TICKS(50));
        if (n <= 0) {
            if ((xTaskGetTickCount() - last_log) > pdMS_TO_TICKS(5000)) {
                last_log = xTaskGetTickCount();
                ESP_LOGI(TAG, "lidar status: rx_bytes=%lu ok_pkts=%lu cs_err=%lu",
                         (unsigned long)g_lidar_rx_bytes,
                         (unsigned long)g_lidar_ok_pkts, (unsigned long)g_lidar_cs_err);
            }
            continue;
        }
        g_lidar_rx_bytes += (uint32_t)n;

        for (int k = 0; k < n; k++) {
            uint8_t c = chunk[k];
            if (st == ST_H0) {
                if (c == 0xAA) st = ST_H1;
            } else if (st == ST_H1) {
                if (c == 0x55) { hdr[0] = 0xAA; hdr[1] = 0x55; hpos = 2; st = ST_HDR; }
                else if (c != 0xAA) st = ST_H0;
            } else if (st == ST_HDR) {
                hdr[hpos++] = c;
                if (hpos == 10) {
                    int cnt = hdr[3];
                    if (cnt <= 0 || cnt > LIDAR_MAX_LSN) { st = ST_H0; continue; }
                    memcpy(pkt, hdr, 10);
                    payload_len = cnt * 2;
                    ppos = 0;
                    st = ST_PAYLOAD;
                }
            } else {
                pkt[10 + ppos++] = c;
                if (ppos == payload_len) {
                    int cnt = hdr[3];
                    uint16_t cs = 0x55AA;
                    cs ^= (uint16_t)(pkt[2] | (pkt[3] << 8));
                    cs ^= (uint16_t)(pkt[4] | (pkt[5] << 8));
                    cs ^= (uint16_t)(pkt[6] | (pkt[7] << 8));
                    for (int i = 0; i < cnt; i++)
                        cs ^= (uint16_t)(pkt[10 + 2*i] | (pkt[11 + 2*i] << 8));
                    uint16_t ocs = (uint16_t)(pkt[8] | (pkt[9] << 8));
                    if (cs == ocs) lidar_handle_packet(pkt, cnt);
                    else g_lidar_cs_err++;
                    st = ST_H0;
                }
            }
        }
    }
}

/* ==================== micro-ROS ==================== */
#define RCCHECK(fn) { rcl_ret_t temp_rc = fn; if((temp_rc != RCL_RET_OK)){ESP_LOGE("RCCHECK","Failed %d: %d. Aborting.",__LINE__,(int)temp_rc);vTaskDelete(NULL);}}
#define RCSOFTCHECK(fn) { rcl_ret_t temp_rc = fn; if((temp_rc != RCL_RET_OK)){ESP_LOGW("RCSOFTCHECK","line %d: %d. Continuing.",__LINE__,(int)temp_rc);}}

rcl_publisher_t odom_pub, imu_pub, scan_pub;
rcl_subscription_t cmd_sub;
geometry_msgs__msg__Twist   cmd;
nav_msgs__msg__Odometry     odom;
sensor_msgs__msg__Imu       imu;
sensor_msgs__msg__LaserScan scan_msg;
static float g_scan_ranges[LIDAR_BINS];

static float cmd_vx = 0, cmd_wz = 0;
static volatile int g_pub_fail = 0;
static int g_ping_tick = 0;
static int g_ping_fail = 0;
static volatile bool g_link_lost = false;
static int g_first_cmd_logged = 0;

static void cmd_callback(const void * msgin)
{
    const geometry_msgs__msg__Twist *t = (const geometry_msgs__msg__Twist*) msgin;
    cmd_vx = t->linear.x;
    cmd_wz = t->angular.z;
}

/* 10Hz 发布 /scan（从雷达任务的完成帧拷贝） */
static void scan_timer_callback(rcl_timer_t * timer, int64_t last_call_time)
{
    RCLC_UNUSED(last_call_time);
    if (timer == NULL) return;
    bool have = false;
    taskENTER_CRITICAL(&g_lidar_mux);
    if (g_lidar_have_scan) {
        memcpy(g_scan_ranges, g_lidar_ready, sizeof(g_scan_ranges));
        g_lidar_have_scan = false;
        have = true;
    }
    taskEXIT_CRITICAL(&g_lidar_mux);
    if (!have) return;
    int64_t us = esp_timer_get_time();
    scan_msg.header.stamp.sec = (int32_t)(us / 1000000);
    scan_msg.header.stamp.nanosec = (uint32_t)((us % 1000000) * 1000);
    rcl_publish(&scan_pub, &scan_msg, NULL);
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

    if (!g_first_cmd_logged && (fabsf(cmd_vx) > 0.001f || fabsf(cmd_wz) > 0.001f)) {
        g_first_cmd_logged = 1;
        ESP_LOGI(TAG, "first cmd: vx=%.2f wz=%.2f -> wheel target L=%.3f R=%.3f m/s (PID closed-loop)",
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

    /* 占位 IMU：未接 QMI8658B 驱动；四路编码器原始计数借未用字段做诊断（同 lab2）
     *   linear_acceleration.x/y = ENC_L1(L1)/ENC_L2(L2)
     *   angular_velocity.x/y    = ENC_R1(R1)/ENC_R2(R2) */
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

    /* 断线检测（WiFi/UDP）
     * 注意：WiFi 经热点时 RTT 抖动大（实测 8~116ms，均值 ~35ms）。原 30ms 超时
     * 在 50Hz timer 正常跑起来后每 500ms ping 一次、约 10s 就凑满 20 次失败，
     * 误判断线并拆掉 micro-ROS 会话（表现为话题十几秒后全部消失、反复重连）。
     * 改为每 1s ping、超时 200ms、连续失败 10 次（≈10s）才判定断线。 */
    if (++g_ping_tick >= 50) {                  /* 50Hz × 50 = 1s */
        g_ping_tick = 0;
        if (rmw_uros_ping_agent(200, 1) != RMW_RET_OK) {
            if (++g_ping_fail >= 10) {          /* ≈10s 连续失败 → 断线 */
                g_ping_fail = 0;
                g_link_lost = true;
            }
        } else {
            g_ping_fail = 0;
        }
    }

    if (rc_odom != RCL_RET_OK && rc_imu != RCL_RET_OK) {
        if (g_pub_fail < 100000) g_pub_fail++;
    } else {
        g_pub_fail = 0;
    }
}

/* 等 agent 就绪（UDP 传输：agent IP/端口来自 sdkconfig） */
static bool wait_for_agent(rclc_support_t * support, rcl_allocator_t * allocator)
{
    while (true) {
        rcl_init_options_t init_options = rcl_get_zero_initialized_init_options();
        if (rcl_init_options_init(&init_options, *allocator) == RCL_RET_OK) {
            rcl_init_options_set_domain_id(&init_options, 20);
            rmw_init_options_t * rmw_options = rcl_init_options_get_rmw_init_options(&init_options);
            rmw_uros_options_set_udp_address(CONFIG_MICRO_ROS_AGENT_IP, CONFIG_MICRO_ROS_AGENT_PORT, rmw_options);
            rcl_ret_t rc = rclc_support_init_with_options(support, 0, NULL, &init_options, allocator);
            rcl_init_options_fini(&init_options);
            if (rc == RCL_RET_OK) {
                if (rmw_uros_ping_agent(1000, 3) == RMW_RET_OK) {
                    ESP_LOGI(TAG, "micro-ROS agent connected via WiFi (%s:%s, domain 20)",
                             CONFIG_MICRO_ROS_AGENT_IP, CONFIG_MICRO_ROS_AGENT_PORT);
                    return true;
                }
                rclc_support_fini(support);
            }
        }
        ESP_LOGW(TAG, "waiting for micro-ROS agent over WiFi (%s:%s)...",
                 CONFIG_MICRO_ROS_AGENT_IP, CONFIG_MICRO_ROS_AGENT_PORT);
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
        if (rclc_node_init_default(&node, "s3_esp32", "", &support) != RCL_RET_OK) {
            rclc_support_fini(&support);
            vTaskDelay(pdMS_TO_TICKS(1000));
            continue;
        }

        bool ok = true;
        ok &= (rclc_publisher_init_default(&odom_pub, &node,
                ROSIDL_GET_MSG_TYPE_SUPPORT(nav_msgs, msg, Odometry), "/odom") == RCL_RET_OK);
        ok &= (rclc_publisher_init_best_effort(&imu_pub, &node,
                ROSIDL_GET_MSG_TYPE_SUPPORT(sensor_msgs, msg, Imu), "/imu") == RCL_RET_OK);
        ok &= (rclc_publisher_init_default(&scan_pub, &node,
                ROSIDL_GET_MSG_TYPE_SUPPORT(sensor_msgs, msg, LaserScan), "/scan") == RCL_RET_OK);
        /* 非阻塞可靠发布：rmw_publish 默认同步等 ACK（confirm_delivery，最长 1000ms），
         * 在 WiFi 往返 10~100ms 抖动下 50Hz timer 被拖到 ~4Hz。把单次等待缩到 3ms：
         * 片段留在可靠流缓冲里，由后续 spin 的心跳/ACKNACK 重传确认（libmicroros MTU=1400、
         * STREAM_HISTORY=8 后 /odom 单包、/scan 2 片）。缓冲满时本次发布直接失败丢弃。 */
        rmw_uros_set_publisher_session_timeout(rcl_publisher_get_rmw_handle(&odom_pub), 3);
        rmw_uros_set_publisher_session_timeout(rcl_publisher_get_rmw_handle(&scan_pub), 3);
        ok &= (rclc_subscription_init_default(&cmd_sub, &node,
                ROSIDL_GET_MSG_TYPE_SUPPORT(geometry_msgs, msg, Twist), "/cmd_vel") == RCL_RET_OK);

        static char odom_frame[] = "odom";
        static char base_frame[] = "base_footprint";
        static char imu_frame[]  = "base_link";
        static char scan_frame[] = "laser_frame";
        odom.header.frame_id.data = odom_frame; odom.header.frame_id.size = strlen(odom_frame); odom.header.frame_id.capacity = sizeof(odom_frame);
        odom.child_frame_id.data  = base_frame; odom.child_frame_id.size  = strlen(base_frame); odom.child_frame_id.capacity  = sizeof(base_frame);
        imu.header.frame_id.data  = imu_frame;  imu.header.frame_id.size  = strlen(imu_frame);  imu.header.frame_id.capacity  = sizeof(imu_frame);

        scan_msg.header.frame_id.data = scan_frame;
        scan_msg.header.frame_id.size = strlen(scan_frame);
        scan_msg.header.frame_id.capacity = sizeof(scan_frame);
        scan_msg.angle_min = -PI;
        scan_msg.angle_max = PI;
        scan_msg.angle_increment = PI / 180.0f;
        scan_msg.time_increment = 0.0f;
        scan_msg.scan_time = 0.1f;
        scan_msg.range_min = 0.05f;
        scan_msg.range_max = 12.0f;
        memset(g_scan_ranges, 0, sizeof(g_scan_ranges));
        scan_msg.ranges.data = g_scan_ranges;
        scan_msg.ranges.size = LIDAR_BINS;
        scan_msg.ranges.capacity = LIDAR_BINS;
        /* 不发布 intensities（X3 Pro 解析器不填强度，原先 361 个 0 白占 1444B，
         * 使 /scan 需要 7 个 500B 分片；置空后 /scan 约 1.5KB，MTU=1400 下仅 2 片） */
        scan_msg.intensities.data = NULL;
        scan_msg.intensities.size = 0;
        scan_msg.intensities.capacity = 0;

        rcl_timer_t timer;
        rcl_timer_t scan_timer;
        ok &= (rclc_timer_init_default(&timer, &support, RCL_MS_TO_NS(20), timer_callback) == RCL_RET_OK);
        /* /scan 用 20ms 轮询「是否有新完成帧」再发布（原 100ms 会与雷达帧率拍频，
         * 发布间隔被量化成 100/200/300ms → 频率抖动大）；仅新帧才发，不制造重复帧 */
        ok &= (rclc_timer_init_default(&scan_timer, &support, RCL_MS_TO_NS(20), scan_timer_callback) == RCL_RET_OK);

        rclc_executor_t executor;
        ok &= (rclc_executor_init(&executor, &support.context, 3, &allocator) == RCL_RET_OK);
        ok &= (rclc_executor_add_timer(&executor, &timer) == RCL_RET_OK);
        ok &= (rclc_executor_add_timer(&executor, &scan_timer) == RCL_RET_OK);
        ok &= (rclc_executor_add_subscription(&executor, &cmd_sub, &cmd, &cmd_callback, ON_NEW_DATA) == RCL_RET_OK);

        if (!ok) {
            ESP_LOGE(TAG, "entity creation failed, retrying...");
            motors_stop_all();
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
                motors_stop_all();
                break;
            }
        }

        cmd_vx = 0; cmd_wz = 0;
        motors_stop_all();
        rclc_executor_fini(&executor);
        rcl_publisher_fini(&odom_pub, &node);
        rcl_publisher_fini(&imu_pub, &node);
        rcl_publisher_fini(&scan_pub, &node);
        rcl_subscription_fini(&cmd_sub, &node);
        rcl_node_fini(&node);
        rclc_support_fini(&support);
    }
}





void app_main(void)
{
    ESP_LOGI(TAG, "s3_esp32_wifi V2 (WiFi UDP + X3 Pro lidar) 启动");





    motors_init();
    motors_stop_all();
    encoders_init();
    /* 10ms 轮速闭环 + 里程计任务（参考 RacingTask Motor_Task：核心1、优先级10） */
    xTaskCreatePinnedToCore(motor_control_task, "motor_ctrl", 6144, NULL, 10, NULL, 1);

    /* X3 Pro 雷达任务（UART1 只开 RX=GPIO18, 115200；GPIO17 输出 M_CTR 恒高）
     * 放在 WiFi 初始化之前：uros_network_interface_initialize() 会阻塞到连上 AP，
     * 若先连 WiFi，AP 不可达时雷达电机与解析都不会启动。 */
    xTaskCreate(lidar_task, "lidar_task", 6144, NULL, 5, NULL);

    /* WiFi 连接 + netif：SSID/密码/agent IP 端口来自 sdkconfig */
    ESP_ERROR_CHECK(uros_network_interface_initialize());

    /* 关闭 WiFi 省电（默认 WIFI_PS_MIN_MODEM）：AP beacon 周期 102.4ms，
     * modem sleep 会把下行包延迟到 wake 窗口，UDP 往返抖到上百 ms，
     * 导致可靠流发布被 ACK 拖到 ~4Hz。板子 USB 供电，无需省电。 */
    ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE));

    /* micro-ROS 任务（UDP 传输，domain 20） */
    xTaskCreate(micro_ros_task, "uros_task", CONFIG_MICRO_ROS_APP_STACK, NULL,
                CONFIG_MICRO_ROS_APP_TASK_PRIO, NULL);
}
