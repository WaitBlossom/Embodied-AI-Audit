#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""remote_loop_map.py —— 无线遥控车走方形一圈建图（闭环 odom + 前向雷达防撞）。

用法（domain 20，板子在线、slam/clock_bridge 在跑）：
  python3 remote_loop_map.py [--side 0.8] [--v 0.15] [--w 0.5] [--turns 4] [--turn left|right]
每段：前进 side 米（按 /odom 位移闭环），左/右转 90°（按 /odom 航向闭环）；前方 ±25° 内 < 0.45m 立即停。
"""
import argparse, math, time
import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from sensor_msgs.msg import LaserScan


def yaw_of(q):
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


def wrap(a):
    while a > math.pi: a -= 2 * math.pi
    while a < -math.pi: a += 2 * math.pi
    return a


class Loop(Node):
    def __init__(self):
        super().__init__("remote_loop_map")
        self.pub = self.create_publisher(Twist, "/cmd_vel", 10)
        self.pos = None; self.yaw = None; self.scan = None
        self.create_subscription(Odometry, "/odom", self.odom_cb, 10)
        self.create_subscription(LaserScan, "/scan_ros", self.scan_cb, 5)

    def odom_cb(self, m):
        p = m.pose.pose.position
        self.pos = (p.x, p.y); self.yaw = yaw_of(m.pose.pose.orientation)

    def scan_cb(self, m):
        self.scan = m

    def front_min(self, half_deg=25.0):
        if self.scan is None: return 99.0
        r = self.scan.ranges; best = 99.0
        for i, v in enumerate(r):
            if v <= 0: continue
            a = math.degrees(self.scan.angle_min + i * self.scan.angle_increment)
            if abs(a) <= half_deg and v < best: best = v
        return best

    def stop(self):
        for _ in range(10):
            self.pub.publish(Twist()); self.spin(0.02)

    def spin(self, dur):
        end = time.time() + dur
        while time.time() < end:
            rclpy.spin_once(self, timeout_sec=0.02)

    def drive_forward(self, dist, v, timeout=30.0):
        x0, y0 = self.pos
        t0 = time.time(); t = Twist(); t.linear.x = v
        while time.time() - t0 < timeout:
            fm = self.front_min()
            if fm < 0.45:
                print(f"  [安全停车] 前方 {fm:.2f}m < 0.45m，中止前进"); self.stop(); return False
            if math.hypot(self.pos[0] - x0, self.pos[1] - y0) >= dist:
                break
            self.pub.publish(t); rclpy.spin_once(self, timeout_sec=0.02)
        self.stop(); self.spin(0.3)
        d = math.hypot(self.pos[0] - x0, self.pos[1] - y0)
        print(f"  前进完成 {d:.3f}m → pos=({self.pos[0]:+.2f},{self.pos[1]:+.2f}) yaw={math.degrees(self.yaw):+.1f}°")
        return True

    def turn(self, deg, w, timeout=25.0):
        tgt = math.radians(abs(deg)); sign = 1.0 if deg > 0 else -1.0
        acc = 0.0; prev = self.yaw; t0 = time.time(); t = Twist(); t.angular.z = sign * w
        while time.time() - t0 < timeout:
            self.pub.publish(t); rclpy.spin_once(self, timeout_sec=0.02)
            if self.yaw is not None:
                acc += wrap(self.yaw - prev); prev = self.yaw
            if abs(acc) >= tgt:
                break
        self.stop(); self.spin(0.4)
        # 用停稳后的 yaw 计算实际转角
        print(f"  转向完成 acc={math.degrees(acc):+.1f}° → yaw={math.degrees(self.yaw):+.1f}°")
        return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--side", type=float, default=0.8)
    ap.add_argument("--v", type=float, default=0.15)
    ap.add_argument("--w", type=float, default=0.5)
    ap.add_argument("--turns", type=int, default=4)
    ap.add_argument("--turn", choices=["left", "right"], default="left")
    a = ap.parse_args()
    rclpy.init(); n = Loop()
    t0 = time.time()
    while (n.pos is None or n.scan is None) and time.time() - t0 < 8:
        rclpy.spin_once(n, timeout_sec=0.1)
    if n.pos is None:
        print("NO ODOM（板子/agent 在线？）"); return
    print(f"start pos=({n.pos[0]:+.2f},{n.pos[1]:+.2f}) yaw={math.degrees(n.yaw):+.1f}° side={a.side}m v={a.v} w={a.w} turn={a.turn}")
    ok = True
    for k in range(a.turns):
        print(f"=== 第 {k+1}/{a.turns} 边 ===")
        if not n.drive_forward(a.side, a.v): ok = False; break
        print(f"  转{('左' if a.turn=='left' else '右')} 90°...")
        n.turn(90.0 if a.turn == "left" else -90.0, a.w)
    n.stop()
    print(f"loop {'完成' if ok else '中止'} end pos=({n.pos[0]:+.2f},{n.pos[1]:+.2f}) yaw={math.degrees(n.yaw):+.1f}°")
    n.destroy_node(); rclpy.shutdown()


if __name__ == "__main__":
    main()
