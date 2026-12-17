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

#include "esp32_serial_transport.h"
#include <rcl/error_handling.h>
#include <rcl/rcl.h>
#include <rclc/executor.h>
#include <rclc/rclc.h>
#include <rmw_microros/rmw_microros.h>
#include <geometry_msgs/msg/twist.h>
#include <nav_msgs/msg/odometry.h>
#include <sensor_msgs/msg/imu.h>

#define RCCHECK(fn) { rcl_ret_t temp_rc = fn; if((temp_rc != RCL_RET_OK)){ESP_LOGE("RCCHECK","Failed %d: %d. Aborting.",__LINE__,(int)temp_rc);vTaskDelete(NULL);}}
#define RCSOFTCHECK(fn) { rcl_ret_t temp_rc = fn; if((temp_rc != RCL_RET_OK)){ESP_LOGW("RCSOFTCHECK","line %d: %d. Continuing.",__LINE__,(int)temp_rc);}}

rcl_publisher_t odom_pub, imu_pub;
rcl_subscription_t cmd_sub;
geometry_msgs__msg__Twist   cmd;
nav_msgs__msg__Odometry     odom;
sensor_msgs__msg__Imu       imu;

static float vx = 0, wz = 0;
static float x = 0, y = 0, th = 0;
static const float DT = 0.02f;   // 50 Hz（与下方 timer 周期一致）

void cmd_callback(const void * msgin)
{
    const geometry_msgs__msg__Twist *t = (const geometry_msgs__msg__Twist*) msgin;
    vx = t->linear.x;
    wz = t->angular.z;
}

void timer_callback(rcl_timer_t * timer, int64_t last_call_time)
{
    RCLC_UNUSED(last_call_time);
    if (timer == NULL) return;

    // 运动学里程计积分（占位：后续换编码器）
    th += wz * DT;
    x  += vx * cosf(th) * DT;
    y  += vx * sinf(th) * DT;

    int64_t us = esp_timer_get_time();
    odom.header.stamp.sec     = (int32_t)(us / 1000000);
    odom.header.stamp.nanosec = (uint32_t)((us % 1000000) * 1000);
    odom.pose.pose.position.x = x;
    odom.pose.pose.position.y = y;
    odom.pose.pose.position.z = 0.0f;
    odom.pose.pose.orientation.z = sinf(th / 2.0f);
    odom.pose.pose.orientation.w = cosf(th / 2.0f);
    odom.twist.twist.linear.x  = vx;
    odom.twist.twist.angular.z = wz;
    RCSOFTCHECK(rcl_publish(&odom_pub, &odom, NULL));

    imu.header.stamp = odom.header.stamp;
    imu.linear_acceleration.z = 9.81f;
    imu.angular_velocity.z = wz;
    imu.orientation.z = sinf(th / 2.0f);
    imu.orientation.w = cosf(th / 2.0f);
    RCSOFTCHECK(rcl_publish(&imu_pub, &imu, NULL));
}

// 等 agent 就绪：反复尝试 init + ping，成功则返回 true
// 作用：agent 后启动 / 中途断开时，板子能自动重连，无需手动复位（满足"一条命令起机"）
static bool wait_for_agent(rclc_support_t * support, rcl_allocator_t * allocator)
{
    while (true) {
        rcl_ret_t rc = rclc_support_init(support, 0, NULL, allocator);
        if (rc == RCL_RET_OK) {
            // ping agent 确认链路可用（1s 超时 × 3 次尝试）
            if (rmw_uros_ping_agent(1000, 3) == RMW_RET_OK) {
                ESP_LOGI("MAIN", "micro-ROS agent connected");
                return true;
            }
            rclc_support_fini(support);
        }
        ESP_LOGW("MAIN", "waiting for micro-ROS agent...");
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
}

void micro_ros_task(void * arg)
{
    rcl_allocator_t allocator = rcl_get_default_allocator();

    while (true) {   // 断线后自动重建（不退出任务）
        rclc_support_t support = {0};

        if (!wait_for_agent(&support, &allocator)) {
            continue;   // 理论上不返回
        }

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
        ok &= (rclc_timer_init_default(&timer, &support, RCL_MS_TO_NS(20), timer_callback) == RCL_RET_OK);  // 50 Hz

        rclc_executor_t executor;
        ok &= (rclc_executor_init(&executor, &support.context, 2, &allocator) == RCL_RET_OK);
        ok &= (rclc_executor_add_timer(&executor, &timer) == RCL_RET_OK);
        ok &= (rclc_executor_add_subscription(&executor, &cmd_sub, &cmd, &cmd_callback, ON_NEW_DATA) == RCL_RET_OK);

        if (!ok) {
            ESP_LOGE("MAIN", "entity creation failed, retrying...");
            rcl_node_fini(&node);
            rclc_support_fini(&support);
            vTaskDelay(pdMS_TO_TICKS(1000));
            continue;
        }

        ESP_LOGI("MAIN", "micro-ROS entities ready, spinning");

        // 主循环：高频 spin 以跟上 50Hz 定时器（旧版 usleep(10000) 会把频率压到 ~21Hz）
        //          每 ~1s 检查一次 agent 是否还在，断线则跳出重建
        int spin_count = 0;
        while (true) {
            rclc_executor_spin_some(&executor, RCL_MS_TO_NS(10));
            usleep(1000);                        // 1ms（勿用 10ms，会拖慢定时器回调）
            if (++spin_count >= 500) {           // 约 0.5~1s
                spin_count = 0;
                if (rmw_uros_ping_agent(100, 1) != RMW_RET_OK) {
                    ESP_LOGW("MAIN", "agent lost, reconnecting...");
                    break;
                }
            }
        }

        // 清理，回到外层循环重建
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
    // micro-ROS 走 UART0（GPIO43/44，接 CP210x USB-TTL 小板）
    static size_t uart_port = UART_NUM_0;

#if defined(RMW_UXRCE_TRANSPORT_CUSTOM)
    rmw_uros_set_custom_transport(
        true,
        (void *)&uart_port,
        esp32_serial_open,
        esp32_serial_close,
        esp32_serial_write,
        esp32_serial_read);
#else
#error micro-ROS transports misconfigured (need RMW_UXRCE_TRANSPORT=custom)
#endif

    xTaskCreate(micro_ros_task, "uros_task", CONFIG_MICRO_ROS_APP_STACK, NULL, CONFIG_MICRO_ROS_APP_TASK_PRIO, NULL);
}
