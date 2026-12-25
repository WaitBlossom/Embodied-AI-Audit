#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""calib_v2.py —— 实车四电机（lab2 底盘 + RacingTask 轮速闭环 PID）标定：
                  直线距离 / 原地旋转 / 速度闭环校验。

固件现状（s3_esp32_wifi/main/main.c，2026-12-25 起）：
  · 四电机 M1/M2 左、M3/M4 右，引脚/极性/编码器（右侧 A/B 对调）对齐 RacingTask/lab2；
  · 10ms 增量式 PID 轮速闭环（kp=1.0 ki=0.2 kd=0.2，死区 200/400 ticks = 512/1023）；
  · /cmd_vel 的 linear.x (m/s) 现在是**实际轮速目标**（不再有旧的 4× 开环增益）。

三个子命令，各自驱动车 + 读 /odom + 让用户输入现场实测值：
  export ROS_DOMAIN_ID=20
  python3 calib_v2.py distance   # 直行 → 标 WHEEL_CIRCLE / ENCODER_CIRCLE
  python3 calib_v2.py rotation   # 原地转 → 标 CAR_WHEEL_BASE
  python3 calib_v2.py speed      # 直行 → 校验 PID 速度闭环跟踪误差（不再回填 CAR_BASE_SPEED）

原理（实测值是"真值"，与速度增益无关）：
  · 轮周长/编码器：驱动已知时长 → 量实际前进距离 d_act → 与 /odom 报的距离 d_rep 比值，
    直接修正 ENCODER_M_PER_PULSE = WHEEL_CIRCLE/ENCODER_CIRCLE。
  · 轮距：原地转 → 量实际转角 → 与 /odom 报的转角比值 → CAR_WHEEL_BASE = 旧值 × (odom角/实测角)。
  · 速度校验：指令 v (m/s) 跑 t 秒 → 实测平均车速 v_act 应≈v（PID 闭环跟踪误差）。

依赖：rclpy、nav_msgs、geometry_msgs（系统 ROS，无需 pip 包）。
"""
import argparse
import math
import threading
import time

import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry


def quat_to_yaw(q):
    """四元数 -> yaw（[-pi, pi]）。"""
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y),
                      1.0 - 2.0 * (q.y * q.y + q.z * q.z))


def wrap_pi(a):
    while a > math.pi:
        a -= 2.0 * math.pi
    while a < -math.pi:
        a += 2.0 * math.pi
    return a


class CalibNode(Node):
    def __init__(self):
        super().__init__("calib_v2")
        self.latest_odom = None
        self.total_dist = 0.0     # 累计直线距离（由里程计位置增量积分）
        self.total_yaw = 0.0      # 累计转角（由 yaw 增量解缠累加）
        self._last_pos = None
        self._last_yaw = None
        self.create_subscription(Odometry, "/odom", self.on_odom, 10)
        self.cmd_pub = self.create_publisher(Twist, "/cmd_vel", 10)
        self.spin_thread = threading.Thread(target=rclpy.spin, args=(self,), daemon=True)

    def on_odom(self, m):
        self.latest_odom = m
        p = m.pose.pose.position
        pos = (p.x, p.y)
        yaw = quat_to_yaw(m.pose.pose.orientation)
        if self._last_pos is not None:
            dx = pos[0] - self._last_pos[0]
            dy = pos[1] - self._last_pos[1]
            self.total_dist += math.hypot(dx, dy)
            self.total_yaw += wrap_pi(yaw - self._last_yaw)
        self._last_pos = pos
        self._last_yaw = yaw

    def start(self):
        self.spin_thread.start()

    def drive(self, vx, wz, seconds):
        """持续发 cmd_vel 持续 seconds 秒，然后多发几次停（可靠流单发会丢/迟到）。"""
        t = Twist()
        t.linear.x = vx
        t.angular.z = wz
        end = time.time() + seconds
        while time.time() < end:
            self.cmd_pub.publish(t)
            time.sleep(0.05)          # 20Hz 持续发
        t.linear.x = 0.0
        t.angular.z = 0.0
        for _ in range(10):           # 多发几次 stop，确保停
            self.cmd_pub.publish(t)
            time.sleep(0.02)
        time.sleep(0.8)               # 等车停稳 + 最后几帧 odom 到位

    def reset(self):
        self.total_dist = 0.0
        self.total_yaw = 0.0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("distance", help="直线行驶标定轮周长/编码器")
    d.add_argument("--v", type=float, default=0.20, help="指令线速度 m/s，PID 目标（默认 0.20）")
    d.add_argument("--t", type=float, default=3.0, help="行驶时长 s（默认 3.0）")
    d.add_argument("--wheel-mm", type=float, default=0.0,
                   help="若已用卡尺量出轮径(直径 mm)，填这里可解出 ENCODER_CIRCLE")

    r = sub.add_parser("rotation", help="原地转标定轮距")
    r.add_argument("--w", type=float, default=0.40, help="指令角速度 rad/s（默认 0.40）")
    r.add_argument("--t", type=float, default=6.0, help="旋转时长 s（默认 6.0）")

    s = sub.add_parser("speed", help="速度闭环校验（指令 m/s vs 实测）")
    s.add_argument("--v", type=float, default=0.30, help="指令线速度 m/s，PID 目标（默认 0.30）")
    s.add_argument("--t", type=float, default=4.0, help="行驶时长 s（默认 4.0）")

    args = ap.parse_args()

    # 当前 main.c 里的值（回填对照用；2026-12-25 两轮实测标定：
    #   第1轮：distance k=0.9701 → 204.2→198.1；rotation 0.9579 → 0.31×0.9701×0.9579=0.288
    #   第2轮：distance k=0.855/0.864=0.9899 → 198.1→196.1；rotation 1.0477 → 0.288×0.9899×1.0477=0.2987）
    CUR_WHEEL_CIRCLE = 196.1
    CUR_ENCODER_CIRCLE = 1040.0
    CUR_WHEEL_BASE = 0.2987
    CUR_MAX_SPEED = 1.0     # MOTOR_MAX_SPEED（RacingTask）

    rclpy.init()
    node = CalibNode()
    node.start()
    time.sleep(1.0)

    try:
        if args.cmd == "distance":
            input("\n[距离标定] 车头贴起始线，前方留 2~4 m 空路，回车开始 → ")
            node.reset()
            node.drive(args.v, 0.0, args.t)
            d_rep = node.total_dist
            print(f"\n里程计报前进距离 = {d_rep:.3f} m")
            d_act = float(input("现场卷尺实测前进距离（米）= ").strip())
            if d_act < 0.05 or d_rep < 0.05:
                print("距离太小，重跑"); return
            k = d_act / d_rep
            new_circle = CUR_WHEEL_CIRCLE * k
            print("\n===== 距离标定结果 =====")
            print(f"  修正系数 k = 实测/里程计 = {d_act:.3f}/{d_rep:.3f} = {k:.4f}")
            print(f"  若只改轮周长：MOTOR_WHEEL_CIRCLE = {CUR_WHEEL_CIRCLE} × {k:.4f} = {new_circle:.1f} mm")
            if args.wheel_mm > 0:
                m_per_pulse = (d_act / d_rep) * (CUR_WHEEL_CIRCLE / CUR_ENCODER_CIRCLE) / 1000.0
                enc = args.wheel_mm / m_per_pulse
                print(f"  已量轮径 {args.wheel_mm:.1f} mm → WHEEL_CIRCLE = π×{args.wheel_mm:.1f} = {math.pi*args.wheel_mm:.1f} mm")
                print(f"  解出 MOTOR_ENCODER_CIRCLE = {enc:.0f} 脉冲/圈")

        elif args.cmd == "rotation":
            input("\n[轮距标定] 车摆正，车头对准地面起始标记，回车开始转 → ")
            node.reset()
            node.drive(0.0, args.w, args.t)
            yaw_rep = node.total_yaw
            print(f"\n里程计报转角 = {yaw_rep:.2f} rad = {math.degrees(yaw_rep):.1f}°")
            act_deg = float(input("现场量实际转角（度，可正可负，取绝对值方向）=").strip())
            act_rad = math.radians(abs(act_deg))
            if abs(yaw_rep) < 0.05 or act_rad < 0.05:
                print("转角太小，重跑"); return
            w_new = CUR_WHEEL_BASE * abs(yaw_rep) / act_rad
            ratio = abs(yaw_rep) / act_rad
            print("\n===== 轮距标定结果 =====")
            print(f"  里程计角/实测角 = {abs(yaw_rep):.3f}/{act_rad:.3f} = {ratio:.4f}")
            print(f"  CAR_WHEEL_BASE = {CUR_WHEEL_BASE} × {ratio:.4f} = {w_new:.4f} m")
            print("  说明：ratio>1 → 车'转不够' → 轮距要调大；ratio<1 → 轮距调小")

        elif args.cmd == "speed":
            input("\n[速度闭环校验] 车头贴起始线，前方留 2~3 m 空路，回车开始 → ")
            node.reset()
            node.drive(args.v, 0.0, args.t)
            d_act = float(input("现场卷尺实测前进距离（米）=").strip())
            v_act = d_act / args.t
            err_pct = (v_act - args.v) / abs(args.v) * 100.0 if args.v != 0 else 0.0
            print("\n===== 速度闭环校验 =====")
            print(f"  指令 v={args.v} m/s（PID 目标）行驶 {args.t}s，实测 {d_act:.2f} m → 平均车速 = {v_act:.3f} m/s")
            print(f"  跟踪误差 = (实测-指令)/指令 = {err_pct:+.1f}%   （目标 ±10%）")
            print(f"  （平均车速含起步加速段，实测略低于指令属正常；上限 MOTOR_MAX_SPEED={CUR_MAX_SPEED} m/s）")
            if abs(err_pct) <= 10.0:
                print("  ✓ 速度闭环正常：/cmd_vel 的 m/s 可信，可用于 sim-to-real 速度对比")
            else:
                print("  ✗ 偏差过大：查 ①电机是否只转部分轮/打滑 ②编码器计数 ③PID 是否生效（启动日志 first cmd）")

    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
