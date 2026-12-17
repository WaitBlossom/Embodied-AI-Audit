#!/usr/bin/env python3
"""sim2real_model_mcu.py — WSL 侧「实车等效模型」

模拟 ESP32-S3 固件的运动学里程计（与 s2_esp32_usb/main/main.c 的积分逻辑一致），
并注入**有效轮距误差**（模拟加装后质量分布改变导致真实轮距 ≠ 图纸轮距）：

  固件按图纸轮距 W_d 反算轮速差下达；物理实际按有效轮距 W_e 转动
  → 实际角速度 = 指令角速度 × (W_d / W_e)

发布：/odom (nav_msgs/Odometry, 里程计=真实运动学输出)
订阅：/cmd_vel (geometry_msgs/Twist)

参数：
  --w-drawing  图纸轮距（固件参数），默认 0.30 m
  --w-effective 有效轮距（真实物理），默认 0.33 m（+10%）
  --noise      里程计噪声（m/step），默认 0.0

⚠️ 说明：本节点是 WSL 侧对实车 MCU 的**等效仿真**，用于在无硬件时完成实验流程；
   硬件就绪后改用真实板子（agent + /dev/robot_mcu），执行器脚本无需改动。
"""
import argparse
import math
import random

import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry


class ModelMCU(Node):
    def __init__(self, w_drawing, w_effective, noise, rate_hz):
        super().__init__('model_mcu')
        self.w_d = w_drawing
        self.w_e = w_effective
        self.noise = noise
        self.dt = 1.0 / rate_hz

        self.vx = 0.0
        self.wz = 0.0
        # 真值（物理）
        self.x = 0.0
        self.y = 0.0
        self.th = 0.0
        # 里程计（固件推算，含噪声）
        self.ox = 0.0
        self.oy = 0.0
        self.oth = 0.0

        self.create_subscription(Twist, '/cmd_vel', self.cmd_cb, 10)
        self.pub = self.create_publisher(Odometry, '/odom', 10)
        # 真值话题：仅仿真提供（相当于现场的卷尺/量角器测量），真实板子没有
        self.gt_pub = self.create_publisher(Odometry, '/ground_truth', 10)
        self.create_timer(self.dt, self.step)

        self.get_logger().info(
            f'模型MCU启动: 图纸轮距={w_drawing:.3f}m 有效轮距={w_effective:.3f}m '
            f'轮距比={w_drawing/w_effective:.4f} 噪声={noise}')

    def cmd_cb(self, msg):
        self.vx = msg.linear.x
        self.wz = msg.angular.z

    def step(self):
        # --- 物理真值：实际角速度按有效轮距缩放 ---
        wz_real = self.wz * (self.w_d / self.w_e)
        self.th += wz_real * self.dt
        self.x += self.vx * math.cos(self.th) * self.dt
        self.y += self.vx * math.sin(self.th) * self.dt

        # --- 里程计：固件按图纸轮距推算（理想，仅加噪声）---
        self.oth += self.wz * self.dt
        self.ox += self.vx * math.cos(self.oth) * self.dt
        self.oy += self.vx * math.sin(self.oth) * self.dt
        if self.noise > 0:
            self.ox += random.gauss(0, self.noise)
            self.oy += random.gauss(0, self.noise)

        # --- 发布里程计（实车对外只有这个）---
        m = Odometry()
        m.header.stamp = self.get_clock().now().to_msg()
        m.header.frame_id = 'odom'
        m.child_frame_id = 'base_footprint'
        m.pose.pose.position.x = self.ox
        m.pose.pose.position.y = self.oy
        m.pose.pose.orientation.z = math.sin(self.oth / 2.0)
        m.pose.pose.orientation.w = math.cos(self.oth / 2.0)
        m.twist.twist.linear.x = self.vx
        m.twist.twist.angular.z = self.wz
        self.pub.publish(m)

        # 真值（物理实际位置）
        g = Odometry()
        g.header.stamp = m.header.stamp
        g.header.frame_id = 'odom'
        g.child_frame_id = 'base_footprint'
        g.pose.pose.position.x = self.x
        g.pose.pose.position.y = self.y
        g.pose.pose.orientation.z = math.sin(self.th / 2.0)
        g.pose.pose.orientation.w = math.cos(self.th / 2.0)
        self.gt_pub.publish(g)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--w-drawing', type=float, default=0.30)
    ap.add_argument('--w-effective', type=float, default=0.33)
    ap.add_argument('--noise', type=float, default=0.0)
    ap.add_argument('--rate', type=float, default=50.0)
    args, _ = ap.parse_known_args()

    rclpy.init()
    node = ModelMCU(args.w_drawing, args.w_effective, args.noise, args.rate)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
