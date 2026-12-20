/*
 * s3_esp32_wifi — MicroROS-V2 控制板（YB-EET01-V2.0）的 WiFi micro-ROS 固件
 *
 * 硬件依据（Yahboom MicroROS-V2 文档，2026-12-14 核对）：
 *   - 主控 ESP32-S3-WROOM-1U-N4R2（4MB flash）
 *   - 左电机 M1: A=GPIO13, B=GPIO14；编码器 H1A=GPIO5, H1B=GPIO4
 *   - 右电机 M2: A=GPIO11, B=GPIO12；编码器 H2A=GPIO7, H2B=GPIO6
 *   - 状态灯 LED1=GPIO48, LED2=GPIO45；蜂鸣器 GPIO47；电池检测 GPIO3
 *   - 雷达接口 UART1: 只开 RX=GPIO18 <- 雷达 TX, 115200 8N1（X3 Pro 无 RX 针，UART1_TX 不分配引脚）
 *     GPIO17 改作 LEDC PWM 输出 -> 雷达 M_CTR（10kHz, 37% ≈ 6Hz 转速）
 *   - 图传模块接口 UART2: TX=GPIO36, RX=GPIO35（本固件未用）
 *   - 雷达型号 YDLIDAR X3 Pro（三角雷达，4 针: VCC/TX/GND/M_CTR，TX 单向 115200 8N1，上电即连续输出）
 *
 * 通信：WiFi STA（UDP micro-ROS 传输），agent 10.197.238.59:9999，domain 20，
 *       发布 /odom(50Hz) /imu(best_effort) /scan(10Hz)，订阅 /cmd_vel。
 *
 * ⚠️ 说明：
 *   - V1 版的电机/编码器引脚与 V2 不同，本文件已按 V2 改正；
 *   - MOTOR_DUTY_MIN=613 / 轮距 0.31 / 1040 脉冲每圈来自 V1 的 310 电机实测，
 *     V2 的 520 电机参数需要重新实测后回填；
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

/* ==================== 小车参数 ==================== */
#define PI                              (3.14159265358979f)

#define CAR_WHEEL_BASE                  (0.31f)     /* TODO: V2 520 电机需重新标定 */
#define CAR_BASE_SPEED                  (0.50f)

#define MOTOR_WHEEL_CIRCLE              (204.2f)    /* mm —— V1 310 电机值，V2 需复核 */
#define MOTOR_ENCODER_CIRCLE            (1040.0f)   /* 脉冲/圈 —— V1 310 电机值，V2 需复核 */
#define ENCODER_MM_PER_PULSE            (MOTOR_WHEEL_CIRCLE / MOTOR_ENCODER_CIRCLE)
#define ENCODER_M_PER_PULSE             (ENCODER_MM_PER_PULSE / 1000.0f)

#define MAX_LINEAR_SPEED                (1.0f)
#define MAX_ANGULAR_SPEED               (2.0f)

/* ==================== V2 引脚定义 ==================== */
#define M1A_GPIO    13      /* 左电机 M1 */
#define M1B_GPIO    14
#define M2A_GPIO    11      /* 右电机 M2 */
#define M2B_GPIO    12

#define H1A_GPIO    5       /* 左编码器 */
#define H1B_GPIO    4
#define H2A_GPIO    7       /* 右编码器 */
#define H2B_GPIO    6

#define MOTOR_LEFT  0
#define MOTOR_RIGHT 1
#define ENC_LEFT    0
#define ENC_RIGHT   1

/* ==================== 电机（2 路，LEDC 25kHz 10bit） ==================== */
#define LEDC_MODE       LEDC_LOW_SPEED_MODE
#define LEDC_TIMER      LEDC_TIMER_0
#define LEDC_FREQ_HZ    25000
#define LEDC_RES        LEDC_TIMER_10_BIT
#define MOTOR_DUTY_MAX  (1023)
#define MOTOR_DUTY_MIN  (613)   /* ⚠️ V1 实测死区（60%），V2 520 电机需重新扫描 */

typedef struct {
    int pin_fwd;
    int pin_rev;
    ledc_channel_t ch_fwd;
    ledc_channel_t ch_rev;
} motor_t;

static motor_t motors[2] = {
    { M1A_GPIO, M1B_GPIO, LEDC_CHANNEL_0, LEDC_CHANNEL_1 },   /* 左 M1 */
    { M2A_GPIO, M2B_GPIO, LEDC_CHANNEL_2, LEDC_CHANNEL_3 },   /* 右 M2 */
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

    for (int i = 0; i < 2; i++) {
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
    ESP_LOGI(TAG, "motors init done: 2 motors x 2 LEDC ch, 25kHz, 10bit");
    ESP_LOGI(TAG, "  M1(L) fwd=GPIO%d rev=GPIO%d | M2(R) fwd=GPIO%d rev=GPIO%d",
             M1A_GPIO, M1B_GPIO, M2A_GPIO, M2B_GPIO);
}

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

static void motors_stop_all(void) { for (int i = 0; i < 2; i++) motor_set(i, 0); }

/* ==================== 编码器（PCNT ×2） ==================== */
static pcnt_unit_handle_t pcnt_units[2];
static pcnt_channel_handle_t pcnt_chans[2][2];

static void encoders_init(void)
{
    const int ea[2] = { H1A_GPIO, H2A_GPIO };
    const int eb[2] = { H1B_GPIO, H2B_GPIO };

    for (int i = 0; i < 2; i++) {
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
    ESP_LOGI(TAG, "encoders init done: H1(GPIO%d/%d) H2(GPIO%d/%d)",
             H1A_GPIO, H1B_GPIO, H2A_GPIO, H2B_GPIO);
}

static int enc_read_delta(int idx)
{
    int v = 0;
    pcnt_unit_get_count(pcnt_units[idx], &v);
    pcnt_unit_clear_count(pcnt_units[idx]);
    return v;
}

/* ==================== 差速运动学 & 里程计 ==================== */
static float odom_x = 0, odom_y = 0, odom_th = 0;
static int g_enc_raw[2] = {0, 0};

static int speed_to_duty(float ratio)
{
    if (ratio > 1.0f)  ratio = 1.0f;
    if (ratio < -1.0f) ratio = -1.0f;
    if (fabsf(ratio) < 0.001f) return 0;

    int sign = (ratio > 0.0f) ? 1 : -1;
    float a = fabsf(ratio);
    int duty = MOTOR_DUTY_MIN + (int)(a * (float)(MOTOR_DUTY_MAX - MOTOR_DUTY_MIN));
    return sign * duty;
}

static void set_wheel_speeds(float v_left, float v_right)
{
    float vmax = (CAR_BASE_SPEED > 0.0f) ? CAR_BASE_SPEED : 0.5f;
    int d_l = speed_to_duty(v_left  / vmax);
    int d_r = speed_to_duty(v_right / vmax);
    motor_set(MOTOR_LEFT,  d_l);
    motor_set(MOTOR_RIGHT, d_r);
}

static void odom_update_from_encoders(void)
{
    int e_l = enc_read_delta(ENC_LEFT);
    int e_r = enc_read_delta(ENC_RIGHT);
    g_enc_raw[0] += e_l;
    g_enc_raw[1] += e_r;

    float ds_l = (float)e_l * ENCODER_M_PER_PULSE;
    float ds_r = (float)e_r * ENCODER_M_PER_PULSE;
    float ds   = (ds_l + ds_r) * 0.5f;
    float dth  = (ds_r - ds_l) / CAR_WHEEL_BASE;

    odom_th += dth;
    odom_x  += ds * cosf(odom_th);
    odom_y  += ds * sinf(odom_th);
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
/* M_CTR PWM：与电机 LEDC 分开用 TIMER_1 / CHANNEL_4（电机占 TIMER_0 / CH0..3） */
#define MCTR_LEDC_TIMER     LEDC_TIMER_1
#define MCTR_LEDC_CHANNEL   LEDC_CHANNEL_4
#define MCTR_PWM_HZ         10000
#define MCTR_DUTY_PCT       37           /* 100%=恒高=默认6Hz；37%≈6Hz；0%=停转 */
#define LIDAR_BINS          361          /* [-pi, pi], 1 deg */
#define LIDAR_MAX_LSN       80

static float g_lidar_bins[LIDAR_BINS];
static float g_lidar_ready[LIDAR_BINS];
static volatile bool g_lidar_have_scan = false;
static portMUX_TYPE g_lidar_mux = portMUX_INITIALIZER_UNLOCKED;
static volatile uint32_t g_lidar_ok_pkts = 0;
static volatile uint32_t g_lidar_cs_err = 0;
static volatile uint32_t g_lidar_rx_bytes = 0;

static void lidar_mctr_pwm_init(void)
{
    ledc_timer_config_t t = {
        .speed_mode      = LEDC_MODE,
        .duty_resolution = LEDC_RES,
        .timer_num       = MCTR_LEDC_TIMER,
        .freq_hz         = MCTR_PWM_HZ,
        .clk_cfg         = LEDC_AUTO_CLK,
    };
    ESP_ERROR_CHECK(ledc_timer_config(&t));

    uint32_t full = (1U << 10) - 1;
    uint32_t duty = (full * MCTR_DUTY_PCT) / 100U;
    ledc_channel_config_t c = {
        .gpio_num   = LIDAR_MCTR_GPIO,
        .speed_mode = LEDC_MODE,
        .channel    = MCTR_LEDC_CHANNEL,
        .intr_type  = LEDC_INTR_DISABLE,
        .timer_sel  = MCTR_LEDC_TIMER,
        .duty       = (int)duty,
        .hpoint     = 0,
    };
    ESP_ERROR_CHECK(ledc_channel_config(&c));
    ESP_ERROR_CHECK(ledc_update_duty(LEDC_MODE, MCTR_LEDC_CHANNEL));
    ESP_LOGI(TAG, "lidar M_CTR PWM: GPIO%d %dHz duty=%d%% (%lu/1023)",
             LIDAR_MCTR_GPIO, MCTR_PWM_HZ, MCTR_DUTY_PCT, (unsigned long)duty);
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
    /* X3 Pro 为单向 TX，UART1_TX 不分配引脚；GPIO17 由 lidar_mctr_pwm_init 接管 */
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

        /* 与 ydlidar_ros2_driver(reversion=false,inverted=false) 一致：
         * raw 0..360 -> ROS [-180,180]，索引 idx = (raw>180 ? raw-180 : raw+180) */
        int deg = (int)ceilf(a);
        if (deg >= 360) deg -= 360;
        int idx = (deg > 180) ? (deg - 180) : (deg + 180);
        if (idx < 0) idx = 0;
        if (idx >= LIDAR_BINS) idx = LIDAR_BINS - 1;
        g_lidar_bins[idx] = range_m;
    }

    if (zero) {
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

    lidar_mctr_pwm_init();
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
        float vmax = (CAR_BASE_SPEED > 0.0f) ? CAR_BASE_SPEED : 0.5f;
        ESP_LOGI(TAG, "first cmd: vx=%.2f wz=%.2f -> duty L=%d R=%d",
                 cmd_vx, cmd_wz, speed_to_duty(v_l / vmax), speed_to_duty(v_r / vmax));
    }

    odom_update_from_encoders();

    int64_t us = esp_timer_get_time();
    odom.header.stamp.sec     = (int32_t)(us / 1000000);
    odom.header.stamp.nanosec = (uint32_t)((us % 1000000) * 1000);
    odom.pose.pose.position.x = odom_x;
    odom.pose.pose.position.y = odom_y;
    odom.pose.pose.position.z = 0.0f;
    odom.pose.pose.orientation.z = sinf(odom_th / 2.0f);
    odom.pose.pose.orientation.w = cosf(odom_th / 2.0f);
    odom.twist.twist.linear.x  = cmd_vx;
    odom.twist.twist.angular.z = cmd_wz;
    rcl_ret_t rc_odom = rcl_publish(&odom_pub, &odom, NULL);

    /* 占位 IMU：未接 QMI8658B 驱动；编码器增量借未用字段做诊断 */
    imu.header.stamp = odom.header.stamp;
    imu.linear_acceleration.x = (double)g_enc_raw[0];
    imu.linear_acceleration.y = (double)g_enc_raw[1];
    imu.linear_acceleration.z = 9.81f;
    imu.angular_velocity.z = cmd_wz;
    imu.orientation.z = sinf(odom_th / 2.0f);
    imu.orientation.w = cosf(odom_th / 2.0f);
    rcl_ret_t rc_imu = rcl_publish(&imu_pub, &imu, NULL);
    g_enc_raw[0] = 0; g_enc_raw[1] = 0;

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
        ok &= (rclc_timer_init_default(&scan_timer, &support, RCL_MS_TO_NS(100), scan_timer_callback) == RCL_RET_OK);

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

    /* X3 Pro 雷达任务（UART1 只开 RX=GPIO18, 115200；GPIO17 输出 M_CTR PWM）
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
