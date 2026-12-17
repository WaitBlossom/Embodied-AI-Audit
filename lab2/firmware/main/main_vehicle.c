/*
 * s2_esp32_usb — ESP32-S3 micro-ROS 固件（实车版）
 *   · micro-ROS over UART0（CP210x USB-TTL）→ /odom /imu /cmd_vel
 *   · 4 路电机 PWM 驱动（LEDC）
 *   · 4 路正交编码器（PCNT）
 *   · 差速运动学 + 编码器里程计（替换占位积分）
 *
 * ⚠️ 待实车接线确认的项已用 [待确认] 标注，接线确定后改参数区即可。
 */

#include <stdio.h>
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

/* ==================== 小车参数（对齐 RacingTask 参考源码）==================== */
#define PI                              (3.14159265358979f)
#define DEG_TO_RAD(deg)                 ((deg) * PI / 180.0f)

// 左右轮距 (m)：图纸值。⚠️ 建议用「原地转 N 圈」法实测标定后回填：
//     有效轮距 = 图纸轮距 × 指令角 ÷ 实测角
#define CAR_WHEEL_BASE                  (0.31f)

// 基础行驶速度 (m/s)：保守起步值 0.50
//   · 最急弯 R=0.35m 时内轮 ≈ 0.50 × 0.386 ≈ 0.19 m/s，先跑通再提速
#define CAR_BASE_SPEED                  (0.50f)

/* 编码器脉冲转距离系数（对齐 RacingTask motor.h）*/
#define MOTOR_WHEEL_CIRCLE              (204.2f)    // 轮周长 mm（≈ 轮径 65.0mm）
#define MOTOR_ENCODER_CIRCLE            (1040.0f)   // 一圈脉冲 = 13线 × 减速比20 × 4倍频
#define ENCODER_MM_PER_PULSE            (MOTOR_WHEEL_CIRCLE / MOTOR_ENCODER_CIRCLE)
#define ENCODER_M_PER_PULSE             (ENCODER_MM_PER_PULSE / 1000.0f)

/* 运动限幅（MAX_LINEAR_SPEED 对齐 RacingTask MOTOR_MAX_SPEED = 1.0）*/
#define MAX_LINEAR_SPEED                (1.0f)      // m/s
#define MAX_ANGULAR_SPEED               (2.0f)      // rad/s

/* ==================== 引脚定义 ==================== */
/* 电机 H 桥输入（每电机 2 脚：A/B）
 * [待确认] 左右分配：实车接线确定后填写
 *   假设（常见四驱差速）：M1/M3 = 左侧，M2/M4 = 右侧
 */
#define M1A_GPIO    4
#define M1B_GPIO    5
#define M2A_GPIO    15
#define M2B_GPIO    16
#define M3A_GPIO    9
#define M3B_GPIO    10
#define M4A_GPIO    13
#define M4B_GPIO    14

/* 编码器 A/B 相
 * [待确认] 左右分配同上
 */
#define H1A_GPIO    6
#define H1B_GPIO    7
#define H2A_GPIO    47
#define H2B_GPIO    48
#define H3A_GPIO    11
#define H3B_GPIO    12
#define H4A_GPIO    1
#define H4B_GPIO    2

/* 左右侧电机/编码器映射
 * 对齐 RacingTask 参考：M1 左前、M2 左后、M3 右前、M4 右后
 * （编码器 H1~H4 与 M1~M4 一一对应）
 */
#define MOTOR_L1    0   /* M1 左前 */
#define MOTOR_L2    1   /* M2 左后 */
#define MOTOR_R1    2   /* M3 右前 */
#define MOTOR_R2    3   /* M4 右后 */
#define ENC_L1      0   /* H1 左前 */
#define ENC_L2      1   /* H2 左后 */
#define ENC_R1      2   /* H3 右前 */
#define ENC_R2      3   /* H4 右后 */

/* ==================== 电机（LEDC）==================== */
/* 对齐 RacingTask pwm_motor.h：PWM 25kHz；死区约为满量程的 50%
 *   RacingTask: 周期 400 ticks（10MHz/25kHz），死区 200 ticks → 有效 200..400
 *   本实现：LEDC 10bit（0..1023），死区 512 → 有效 512..1023
 */
#define LEDC_MODE       LEDC_LOW_SPEED_MODE
#define LEDC_TIMER      LEDC_TIMER_0
#define LEDC_FREQ_HZ    25000          /* 对齐 PWM_MOTOR_FREQ_HZ */
#define LEDC_RES        LEDC_TIMER_10_BIT      /* 0..1023 */
#define MOTOR_DUTY_MAX  (1023)         /* 满量程 */
#define MOTOR_DUTY_MIN  (512)          /* 死区（对齐 200/400 = 50%）*/

typedef struct { int gpio_a, gpio_b; ledc_channel_t ch_a; } motor_t;

/* ⚠️ ESP32-S3 的 LEDC 在 LOW_SPEED_MODE 下只有 4 个有效通道(CH0~3)，
 *    用 CH4~7 会写入无效硬件通道 → 无 PWM 输出（M3/M4 不转的原因）。
 *    故每电机只用 1 路 PWM + 1 路 GPIO 方向（H 桥标准接法，兼容 TB6612/DRV8833/L298）。*/
static motor_t motors[4] = {
    { M1A_GPIO, M1B_GPIO, LEDC_CHANNEL_0 },
    { M2A_GPIO, M2B_GPIO, LEDC_CHANNEL_1 },
    { M3A_GPIO, M3B_GPIO, LEDC_CHANNEL_2 },
    { M4A_GPIO, M4B_GPIO, LEDC_CHANNEL_3 },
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
        /* A 脚：PWM 输出 */
        ledc_channel_config_t c = {
            .speed_mode = LEDC_MODE,
            .timer_sel  = LEDC_TIMER,
            .intr_type  = LEDC_INTR_DISABLE,
            .duty       = 0,
            .hpoint     = 0,
            .gpio_num   = motors[i].gpio_a,
            .channel    = motors[i].ch_a,
        };
        ESP_ERROR_CHECK(ledc_channel_config(&c));

        /* B 脚：普通 GPIO 输出（方向）*/
        gpio_config_t io = {
            .pin_bit_mask = (1ULL << motors[i].gpio_b),
            .mode         = GPIO_MODE_OUTPUT,
            .pull_up_en   = GPIO_PULLUP_DISABLE,
            .pull_down_en = GPIO_PULLDOWN_DISABLE,
            .intr_type    = GPIO_INTR_DISABLE,
        };
        ESP_ERROR_CHECK(gpio_config(&io));
        gpio_set_level(motors[i].gpio_b, 0);
    }
    ESP_LOGI(TAG, "motors init done (LEDC CH0-3 + GPIO dir)");
}


/* duty: -1023..1023（正=正转，负=反转）
 * H 桥标准接法：A 脚输出 PWM，B 脚输出方向电平
 *   正转：A=PWM, B=0
 *   反转：A=PWM, B=1
 *   停止：A=0,   B=0
 */
static void motor_set(int idx, int duty)
{
    if (duty > MOTOR_DUTY_MAX)  duty = MOTOR_DUTY_MAX;
    if (duty < -MOTOR_DUTY_MAX) duty = -MOTOR_DUTY_MAX;

    motor_t *m = &motors[idx];
    int mag = (duty >= 0) ? duty : -duty;

    ledc_set_duty(LEDC_MODE, m->ch_a, mag);
    ledc_update_duty(LEDC_MODE, m->ch_a);
    gpio_set_level(m->gpio_b, (duty < 0) ? 1 : 0);
}

static void motors_stop_all(void) { for (int i = 0; i < 4; i++) motor_set(i, 0); }

/* ==================== 编码器（PCNT）==================== */
static pcnt_unit_handle_t pcnt_units[4];
static pcnt_channel_handle_t pcnt_chans[4][2];

static void encoders_init(void)
{
    const int ea[4] = { H1A_GPIO, H2A_GPIO, H3A_GPIO, H4A_GPIO };
    const int eb[4] = { H1B_GPIO, H2B_GPIO, H3B_GPIO, H4B_GPIO };

    for (int i = 0; i < 4; i++) {
        pcnt_unit_config_t ucfg = { .high_limit = 30000, .low_limit = -30000 };
        ESP_ERROR_CHECK(pcnt_new_unit(&ucfg, &pcnt_units[i]));

        pcnt_glitch_filter_config_t fcfg = { .max_glitch_ns = 1000 };
        ESP_ERROR_CHECK(pcnt_unit_set_glitch_filter(pcnt_units[i], &fcfg));

        pcnt_channel_handle_t ca = NULL, cb = NULL;
        pcnt_chan_config_t ccfg_a = { .edge_gpio_num = ea[i], .level_gpio_num = eb[i] };
        pcnt_chan_config_t ccfg_b = { .edge_gpio_num = eb[i], .level_gpio_num = ea[i] };
        ESP_ERROR_CHECK(pcnt_new_channel(pcnt_units[i], &ccfg_a, &ca));
        ESP_ERROR_CHECK(pcnt_new_channel(pcnt_units[i], &ccfg_b, &cb));

        /* 正交解码：A 边沿 + B 电平决定方向 */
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

/* ==================== 差速运动学 & 里程计 ==================== */
static float odom_x = 0, odom_y = 0, odom_th = 0;

/* 速度比 → PWM duty（含死区补偿：|ratio| 映射到 [MOTOR_DUTY_MIN, MOTOR_DUTY_MAX]）
 * 死区补偿必要性：低占空比电机不转，直接线性映射会导致低速不动、里程计不累积
 */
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

/* 把左右轮线速度 (m/s) 转成 PWM duty（带死区补偿） */
static void set_wheel_speeds(float v_left, float v_right)
{
    float vmax = (CAR_BASE_SPEED > 0.0f) ? CAR_BASE_SPEED : 0.5f;
    int d_l = speed_to_duty(v_left  / vmax);
    int d_r = speed_to_duty(v_right / vmax);
    motor_set(MOTOR_L1, d_l); motor_set(MOTOR_L2, d_l);
    motor_set(MOTOR_R1, d_r); motor_set(MOTOR_R2, d_r);
}

/* 由编码器增量更新里程计（差速模型，用 CAR_WHEEL_BASE） */
static void odom_update_from_encoders(void)
{
    int e_l1 = enc_read_delta(ENC_L1), e_l2 = enc_read_delta(ENC_L2);
    int e_r1 = enc_read_delta(ENC_R1), e_r2 = enc_read_delta(ENC_R2);

    float pulses_l = (e_l1 + e_l2) * 0.5f;
    float pulses_r = (e_r1 + e_r2) * 0.5f;

    float ds_l = pulses_l * ENCODER_M_PER_PULSE;   /* 左轮位移 (m) */
    float ds_r = pulses_r * ENCODER_M_PER_PULSE;   /* 右轮位移 (m) */

    float ds     = (ds_l + ds_r) * 0.5f;
    float dtheta = (ds_r - ds_l) / CAR_WHEEL_BASE;

    odom_th += dtheta;
    odom_x  += ds * cosf(odom_th);
    odom_y  += ds * sinf(odom_th);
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
static volatile int g_pub_fail = 0;   /* 连续发布失败计数（零阻塞断线检测用）*/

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

    /* 1) 指令限幅 */
    if (cmd_vx >  MAX_LINEAR_SPEED)  cmd_vx =  MAX_LINEAR_SPEED;
    if (cmd_vx < -MAX_LINEAR_SPEED)  cmd_vx = -MAX_LINEAR_SPEED;
    if (cmd_wz >  MAX_ANGULAR_SPEED) cmd_wz =  MAX_ANGULAR_SPEED;
    if (cmd_wz < -MAX_ANGULAR_SPEED) cmd_wz = -MAX_ANGULAR_SPEED;

    /* 2) 差速逆解：vx/wz → 左右轮线速度 */
    float half = CAR_WHEEL_BASE * 0.5f;
    float v_l = cmd_vx - cmd_wz * half;
    float v_r = cmd_vx + cmd_wz * half;

    /* 3) 驱动电机 */
    set_wheel_speeds(v_l, v_r);

    /* 4) 编码器里程计 */
    odom_update_from_encoders();

    /* 5) 发布 /odom */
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

    /* 6) 发布 /imu（无 IMU 芯片时占位；接入后可换真实读数） */
    imu.header.stamp = odom.header.stamp;
    imu.linear_acceleration.z = 9.81f;
    imu.angular_velocity.z = cmd_wz;
    imu.orientation.z = sinf(odom_th / 2.0f);
    imu.orientation.w = cosf(odom_th / 2.0f);
    rcl_ret_t rc_imu = rcl_publish(&imu_pub, &imu, NULL);

    /* 7) 零阻塞断线检测：两条都失败才计数（避免 ping 阻塞主循环造成周期卡顿）*/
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
            motors_stop_all();
            rcl_node_fini(&node); rclc_support_fini(&support);
            vTaskDelay(pdMS_TO_TICKS(1000));
            continue;
        }

        ESP_LOGI(TAG, "micro-ROS entities ready, spinning");

        /* 主循环：纯 spin，不做阻塞式 ping（ping 会阻塞 100ms 导致 /odom 周期卡顿）
         * 断线检测：timer_callback 里 publish 失败计数（零额外开销）
         * 断线处理：break 回外层 → 清理实体 → wait_for_agent() 重建会话
         *   阈值 250 ≈ 连续 5s 两条都失败才判定（避免串口抖动误触发）
         *   ⚠️ 不用 esp_restart()：实测会陷入重启/等待循环导致板子卡死(0 字节) */
        g_pub_fail = 0;
        while (true) {
            rclc_executor_spin_some(&executor, RCL_MS_TO_NS(10));
            usleep(1000);
            if (g_pub_fail > 250) {   /* 连续约 5s 发布失败 → 判定断线 */
                ESP_LOGW(TAG, "agent lost (publish failed), reconnecting...");
                motors_stop_all();
                break;                /* 回到外层循环重建 */
            }
        }

        /* 断线：停车 + 清理，回到外层重建 */
        cmd_vx = 0; cmd_wz = 0;
        motors_stop_all();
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
    ESP_LOGI(TAG, "s2_esp32 (实车版) 启动");

    /* 硬件初始化 */
    motors_init();
    motors_stop_all();
    encoders_init();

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
