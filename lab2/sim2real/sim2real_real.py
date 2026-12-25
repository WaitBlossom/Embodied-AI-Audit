#!/usr/bin/env python3
"""sim2real_real.py — 实车侧执行器（ROS2，硬件/模型通用）

与孪生侧完全相同的控制逻辑与目标量，但闭环反馈用 **/odom（里程计，红）**
（实车对外只有里程计；真值需现场卷尺/量角器测量）。

模式：
  --mode calib   标定：原地转 1800°（5 圈），记录里程计角 + 真值角（仿真时）
  --mode seq     主序列：直行 1.0m → 停 1s → 左转 90° → 直行 0.5m
  --mode check   复测：原地转 90°，验证回填轮距后精度

⚠️ turn() 已改为「提前刹车 + 停稳 + 残差闭环修正」（2026-10-13，修滑行缺陷）。
   因此转角是**闭环到 /odom 的**：结束时 odom 累计角≈指令角，实车残差由轮距标定决定。
   现场只需量标记的残角 θ_r，整圈数可按 5 圈计（轮距误差在 10% 以内时成立）。

若存在 /ground_truth（WSL 仿真模型提供，相当于现场实测），一并记录。

用法：
  python3 sim2real_real.py --mode seq  --out run1.json
  python3 sim2real_real.py --mode calib --out calib.json
"""
import argparse
import json
import math
import time

import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry

# ---- 速度限幅（必须与固件一致）----
# 固件 s2_esp32_usb/main/main.c（v6，2026-12-25）：四电机 + 参考 RacingTask 的 10ms 轮速闭环 PID
#   MAX_LINEAR_SPEED = 1.00 m/s   ← 指令硬限幅（RacingTask MOTOR_MAX_SPEED）
#   MOTOR_MAX_SPEED  = 1.00 m/s   ← 每轮 PID 目标上限
#   CAR_WHEEL_BASE   = 0.2987 m   ← 2026-12-25 第2轮 rotation 0.288×0.9899×1.0477
#   MOTOR_WHEEL_CIRCLE   = 196.1 mm   (2026-12-25 两轮标定 204.2→198.1→196.1)
#   MOTOR_ENCODER_CIRCLE = 1040       (13线 × 减速比20 × 4倍频)
#   PID: 增量式 kp=1.0 ki=0.2 kd=0.2；死区 200/400 ticks（50%）
# 指令 v/w 现在是轮速闭环目标，实际速度应≈指令（旧的 4× 开环增益 C1 已消除）
VX = 0.35
WZ = 0.60
SLOW_ZONE = 0.08

# ---- turn() 闭环参数 ----------------------------------------------------
# 修 D1（滑行缺陷）：旧版转到位才切断指令，实车会再滑行 ~66°。
# 现在改为「按实测角速度提前刹车 → 停稳 → 重读 odom 求残差 → 短脉冲修正」。
TURN_TOL_DEG         = 1.5    # 残差死区（度）：停稳后 |残差| ≤ 此值即到位
TURN_COAST_S         = 0.35   # 估计的"切断指令后还会转"的时间(s)，用于提前刹车
TURN_MIN_LEAD_DEG    = 6.0    # 提前刹车的最小提前量（度），防止过早切断
TURN_COARSE_LEAD_DEG = 10.0   # 距目标这么近时粗转降速
TURN_COARSE_SLOW     = 0.30   # 粗转降速比例
TURN_SETTLE_S        = 0.70   # 每次下发 0 速后等车真正停稳的时间
TURN_FIX_WZ          = 0.30   # 修正脉冲的角速度 (rad/s)
TURN_FIX_MIN_S       = 0.04   # 单个修正脉冲最短时长 (s)
TURN_FIX_MAX_S       = 0.35   # 单个修正脉冲最长时长 (s)
TURN_FIX_MIN_RATE    = 0.15   # 修正速率估计的下限 (rad/s)
TURN_FIX_MIN_SCALE   = 0.15   # 来回震荡时脉冲时长的最小缩放
TURN_MAX_FIX         = 50     # 最多修正多少轮


def norm_ang(a):
    while a > math.pi:
        a -= 2 * math.pi
    while a < -math.pi:
        a += 2 * math.pi
    return a


class RealRunner(Node):
    def __init__(self):
        super().__init__('sim2real_real')
        self.pub = self.create_publisher(Twist, '/cmd_vel', 10)
        self.odom = None            # 里程计位姿
        self.gt = None              # 真值位姿（仿真才有）
        self.wz_cmd = WZ            # 可调角速度（标定模式用更快速度）
        self.last_turn_deg = 0.0    # 最近一次 turn 的累计转角
        self.create_subscription(Odometry, '/odom', self.odom_cb, 10)
        self.create_subscription(Odometry, '/ground_truth', self.gt_cb, 10)
        self.traj = []
        self.t_start = time.time()

    def odom_cb(self, m):
        q = m.pose.pose.orientation
        yaw = math.atan2(2 * (q.w * q.z + q.x * q.y),
                         1 - 2 * (q.y ** 2 + q.z ** 2))
        self.odom = (m.pose.pose.position.x, m.pose.pose.position.y, yaw)

    def gt_cb(self, m):
        q = m.pose.pose.orientation
        yaw = math.atan2(2 * (q.w * q.z + q.x * q.y),
                         1 - 2 * (q.y ** 2 + q.z ** 2))
        self.gt = (m.pose.pose.position.x, m.pose.pose.position.y, yaw)

    def drive(self, vx, wz):
        t = Twist()
        t.linear.x = vx
        t.angular.z = wz
        self.pub.publish(t)

    def log(self, phase):
        o = self.odom or (0, 0, 0)
        g = self.gt or (0, 0, 0)
        self.traj.append({"t": round(time.time() - self.t_start, 3), "phase": phase,
                          "ox": o[0], "oy": o[1], "oyaw": o[2],
                          "gx": g[0], "gy": g[1], "gyaw": g[2]})

    def wait_odom(self, timeout=5.0):
        t = time.time()
        while self.odom is None and time.time() - t < timeout:
            rclpy.spin_once(self, timeout_sec=0.1)
        return self.odom is not None

    def spin_for(self, dur, phase, vx=0.0, wz=0.0):
        end = time.time() + dur
        while time.time() < end:
            self.drive(vx, wz)
            rclpy.spin_once(self, timeout_sec=0.01)
            self.log(phase)

    def go_straight(self, target, phase, timeout=20.0):
        o0 = self.odom
        t_lim = time.time() + timeout
        while time.time() < t_lim:
            rclpy.spin_once(self, timeout_sec=0.01)
            o = self.odom
            d = math.hypot(o[0] - o0[0], o[1] - o0[1])
            if d >= target:
                break
            v = VX if (target - d) > SLOW_ZONE else VX * 0.35
            self.drive(v, 0.0)
            self.log(phase)
        self.spin_for(0.3, phase + '_brake')

    def turn(self, target_deg, phase, timeout=90.0):
        """原地转 target_deg（支持 >360°，用增量累加避免角度归一化丢圈）。

        修 D1（滑行缺陷）后的三段式：
          ① 粗转：按**实测角速度**提前刹车（滑行时间估计 × 实测速率），
             而不是转到位才切断指令；
          ② 停稳：下发 0 速并等车真正停住，期间读数继续入账；
          ③ 残差修正：重读 odom 求残差，用与之匹配的短脉冲闭环逼近，
             允许反向修正（转过头了就往回转），直到 |残差| ≤ TURN_TOL_DEG。

        accum 全程累计（含停稳与修正），所以 turn_accum_deg 现在与 dyaw_deg
        口径一致，不再有"D2 两个角对不上"的问题。
        """
        tgt = math.radians(target_deg)
        sign = 1.0 if target_deg >= 0 else -1.0
        t_lim = time.time() + timeout
        prev = self.odom[2]
        accum = 0.0
        hold = [1.0]                    # 修正脉冲时长缩放；来回震荡时减半

        def pump(dur, w):
            """下发 w 共 dur 秒，期间持续累计转角并记录轨迹"""
            nonlocal prev, accum
            end = time.time() + dur
            while time.time() < end:
                self.drive(0.0, w)
                rclpy.spin_once(self, timeout_sec=0.01)
                cur = self.odom[2]
                accum += norm_ang(cur - prev)
                prev = cur
                self.log(phase)

        # ---- ① 粗转：提前刹车 ----
        t_c0, rate = time.time(), 0.0
        while time.time() < t_lim:
            left = abs(tgt) - abs(accum)
            if left <= 0.0:
                break
            el = time.time() - t_c0
            if el > 0.3 and abs(accum) > math.radians(10):
                rate = abs(accum) / el          # rad/s，实测（本车指令/实际有增益差）
            lead = max(rate * TURN_COAST_S, math.radians(TURN_MIN_LEAD_DEG))
            if left <= lead:
                break
            w = sign * (self.wz_cmd if left > math.radians(TURN_COARSE_LEAD_DEG)
                        else self.wz_cmd * TURN_COARSE_SLOW)
            pump(0.02, w)

        # ---- ②③ 停稳 + 闭环残差修正 ----
        prev_err = None
        for _ in range(TURN_MAX_FIX):
            if time.time() >= t_lim:
                break
            pump(TURN_SETTLE_S, 0.0)                 # 停稳；期间读数继续入账
            err = abs(tgt) - abs(accum)              # 正=还差，负=转过头了
            if abs(math.degrees(err)) <= TURN_TOL_DEG:
                break
            if prev_err is not None and (err > 0) != (prev_err > 0):
                hold[0] = max(hold[0] * 0.5, TURN_FIX_MIN_SCALE)
            r_low = max(rate * (TURN_FIX_WZ / abs(self.wz_cmd)), TURN_FIX_MIN_RATE)
            dur = min(max(abs(err) / r_low * hold[0], TURN_FIX_MIN_S), TURN_FIX_MAX_S)
            pump(dur, sign * TURN_FIX_WZ * (1.0 if err > 0 else -1.0))
            prev_err = err

        pump(TURN_SETTLE_S, 0.0)                     # 最终停稳，读数入账
        self.last_turn_deg = math.degrees(accum)     # 记录累计转角

    def stop(self, dur=1.0, phase='stop'):
        self.spin_for(dur, phase)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', choices=['calib', 'seq', 'check'], default='seq')
    ap.add_argument('--out', default='/tmp/real_run.json')
    ap.add_argument('--turn-deg', type=float, default=90.0)
    args, _ = ap.parse_known_args()

    rclpy.init()
    n = RealRunner()
    if not n.wait_odom():
        print('[real] !! 未收到 /odom，检查 agent/板子或模型节点')
        n.destroy_node(); rclpy.shutdown(); return

    o0 = n.odom
    g0 = n.gt
    # 仿真时等待 /ground_truth 到达（真实硬件无此话题，不影响）
    if g0 is None:
        for _ in range(30):
            rclpy.spin_once(n, timeout_sec=0.05)
            if n.gt is not None:
                break
        g0 = n.gt
        o0 = n.odom
    n.t_start = time.time()
    print(f'[real] start odom=({o0[0]:.3f},{o0[1]:.3f},{math.degrees(o0[2]):.2f}deg)'
          + (f' gt=({g0[0]:.3f},{g0[1]:.3f},{math.degrees(g0[2]):.2f}deg)' if g0 else ''))

    if args.mode == 'calib':
        # 标定：原地转 1800°（5 圈）。
        # wz 0.35（2026-10-13 降速）；v6 起固件是 RacingTask 式轮速闭环 PID（10ms），
        # 实际角速度 ≈ 指令值（旧版开环 4× 增益 C1 已消除），重新实测残角更可信。
        n.wz_cmd = 0.35
        n.turn(1800.0, 'calib1800', timeout=180.0)   # 降速后需更长超时
        n.stop(1.0, 'settle')
    elif args.mode == 'check':
        n.turn(args.turn_deg, f'check{int(args.turn_deg)}', timeout=60.0)
        n.stop(1.0, 'settle')
    else:
        n.go_straight(1.00, 'fwd1')      # 直行 1.0 m
        n.stop(1.0, 'stop')              # 停 1 s
        n.turn(90.0, 'turn')             # 左转 90°
        n.go_straight(0.50, 'fwd2')      # 直行 0.5 m
        n.stop(1.0, 'settle')

    o1 = n.odom
    g1 = n.gt
    result = {
        "side": "real" if not g1 else "real_model",
        "mode": args.mode,
        "start_odom": {"x": o0[0], "y": o0[1], "yaw": o0[2]},
        "end_odom": {"x": o1[0], "y": o1[1], "yaw": o1[2]},
        "odom_disp": {"dx": o1[0] - o0[0], "dy": o1[1] - o0[1],
                      "dist": math.hypot(o1[0] - o0[0], o1[1] - o0[1]),
                      "dyaw_deg": math.degrees(norm_ang(o1[2] - o0[2])),
                      "turn_accum_deg": n.last_turn_deg},
        "duration_s": round(time.time() - n.t_start, 2),
        "traj": n.traj,
    }
    if g0 and g1:
        result["start_truth"] = {"x": g0[0], "y": g0[1], "yaw": g0[2]}
        result["end_truth"] = {"x": g1[0], "y": g1[1], "yaw": g1[2]}
        result["truth_disp"] = {"dx": g1[0] - g0[0], "dy": g1[1] - g0[1],
                                "dist": math.hypot(g1[0] - g0[0], g1[1] - g0[1]),
                                "dyaw_deg": math.degrees(norm_ang(g1[2] - g0[2]))}

    with open(args.out, 'w') as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    print(f'[real] end   odom=({o1[0]:.3f},{o1[1]:.3f},{math.degrees(o1[2]):.2f}deg)'
          + (f' gt=({g1[0]:.3f},{g1[1]:.3f},{math.degrees(g1[2]):.2f}deg)' if g1 else ''))
    print(f"[real] 里程计位移 {result['odom_disp']['dist']:.3f}m "
          f"转角 {result['odom_disp']['dyaw_deg']:.2f}°")
    if "truth_disp" in result:
        print(f"[real] 真值位移   {result['truth_disp']['dist']:.3f}m "
              f"转角 {result['truth_disp']['dyaw_deg']:.2f}°")
    print(f"[real] 耗时 {result['duration_s']}s → {args.out}")

    n.destroy_node(); rclpy.shutdown()


if __name__ == '__main__':
    main()
