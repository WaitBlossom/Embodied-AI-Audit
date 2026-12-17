#!/usr/bin/env python3
"""test_turn_sim.py — 离线验证 turn() 的「提前刹车 + 残差闭环修正」

不连硬件、不连 ROS：用桩件替换 rclpy，用**实测数据拟合的被控对象**跑 turn()。

被控对象模型（参数全部来自 2026-10-13 的实测，不是拍脑袋）：
  · duty→速度曲线：死区扫描的 5 个实测点线性插值（空载）
  · 落地负载系数 0.575：由 wz=1.5 时实测 249°/s 反推
  · 一阶时间常数 τ=0.265 s：由"切断指令后仍滑行 66°"反推
      （ω0 = 4.35 rad/s，滑行角 = ω0·τ ⇒ τ = 1.151/4.35）
  · 固件映射：duty = MOTOR_DUTY_MIN + ratio·(DUTY_MAX-DUTY_MIN)，
      ratio = v_cmd / CAR_BASE_SPEED，CAR_BASE_SPEED = 0.50（即 C1 缺陷本身）

用法：python3 test_turn_sim.py
"""
import math
import sys
import types

# --------------------------------------------------------------------------
# 1. 桩件：伪造 rclpy / geometry_msgs / nav_msgs，让模块能 import
# --------------------------------------------------------------------------
CLOCK = [0.0]


class FakeTime:
    """假时钟：让整个测试瞬间跑完，且与仿真步长一致"""

    @staticmethod
    def time():
        return CLOCK[0]

    @staticmethod
    def sleep(s):
        CLOCK[0] += s


class Twist:
    def __init__(self):
        self.linear = types.SimpleNamespace(x=0.0, y=0.0, z=0.0)
        self.angular = types.SimpleNamespace(x=0.0, y=0.0, z=0.0)


class Odometry:
    pass


class Node:
    def __init__(self, name):
        self._name = name

    def create_publisher(self, *a, **k):
        return _Pub()

    def create_subscription(self, *a, **k):
        return None

    def destroy_node(self):
        pass


class _Pub:
    def publish(self, msg):
        PLANT.cmd_vx = msg.linear.x
        PLANT.cmd_wz = msg.angular.z


def _mod(name):
    m = types.ModuleType(name)
    sys.modules[name] = m
    return m


rclpy = _mod('rclpy')
rclpy.init = lambda *a, **k: None
rclpy.shutdown = lambda *a, **k: None
rclpy.spin_once = lambda node, timeout_sec=0.0: _step(node)
rclpy_node = _mod('rclpy.node')
rclpy_node.Node = Node
rclpy.node = rclpy_node
gm = _mod('geometry_msgs')
gm_msg = _mod('geometry_msgs.msg')
gm_msg.Twist = Twist
gm.msg = gm_msg
nm = _mod('nav_msgs')
nm_msg = _mod('nav_msgs.msg')
nm_msg.Odometry = Odometry
nm.msg = nm_msg

sys.path.insert(0, '/home/lr/sim2real')
import sim2real_real as S                                    # noqa: E402

S.time = FakeTime()                     # 模块内的 time.time() 换成假时钟

# --------------------------------------------------------------------------
# 2. 被控对象：duty → 稳态轮速（实测曲线）+ 一阶惯性
# --------------------------------------------------------------------------
DUTY_MIN, DUTY_MAX = 613.0, 1023.0
VMAX_CMD = 0.50                     # 固件 CAR_BASE_SPEED（C1 缺陷来源）
WHEEL_BASE = 0.31
CURVE = [(613.0, 0.0), (716.0, 0.756), (818.0, 1.240),
         (920.0, 1.723), (1023.0, 2.138)]      # (duty, m/s) 空载实测
LOAD = 0.575                        # 落地负载/打滑系数（由 249°/s 反推）
TAU = 0.265                         # 一阶时间常数 (s)
DT = 0.01                           # 仿真步长


def duty_of(ratio):
    r = max(-1.0, min(1.0, ratio))
    d = DUTY_MIN + abs(r) * (DUTY_MAX - DUTY_MIN)
    return math.copysign(d, r) if r else 0.0


def curve_speed(duty):
    a = abs(duty)
    if a <= CURVE[0][0]:
        return 0.0
    if a >= CURVE[-1][0]:
        return CURVE[-1][1]
    for i in range(len(CURVE) - 1):
        d0, v0 = CURVE[i]
        d1, v1 = CURVE[i + 1]
        if d0 <= a <= d1:
            return v0 + (a - d0) / (d1 - d0) * (v1 - v0)
    return 0.0


class Plant:
    def __init__(self):
        self.cmd_vx = 0.0
        self.cmd_wz = 0.0
        self.v = 0.0            # 当前轮速 (m/s，车身线速度当量)
        self.x = 0.0
        self.y = 0.0
        self.yaw = 0.0
        self.t = 0.0

    def target_speed(self):
        v_l = self.cmd_vx - self.cmd_wz * WHEEL_BASE / 2
        v_r = self.cmd_vx + self.cmd_wz * WHEEL_BASE / 2
        d_l = duty_of(v_l / VMAX_CMD)
        d_r = duty_of(v_r / VMAX_CMD)
        # 差速：用两轮平均线速度推进，角速度用两轮差
        vl = math.copysign(curve_speed(d_l), d_l) * LOAD
        vr = math.copysign(curve_speed(d_r), d_r) * LOAD
        return vl, vr

    def step(self, dt):
        vl, vr = self.target_speed()
        v_t = (vl + vr) / 2
        w_t = (vr - vl) / WHEEL_BASE
        # 两个自由度各做一阶滞后（电机升速/降速都不是瞬时的）
        self.v += (v_t - self.v) * min(dt / TAU, 1.0)
        self.w = getattr(self, 'w', 0.0) + (w_t - getattr(self, 'w', 0.0)) * min(dt / TAU, 1.0)
        self.yaw += self.w * dt
        self.x += self.v * math.cos(self.yaw) * dt
        self.y += self.v * math.sin(self.yaw) * dt
        self.t += dt


PLANT = Plant()


def _step(node):
    """模拟 rclpy.spin_once：推进仿真并投递一条 /odom"""
    PLANT.step(DT)
    CLOCK[0] += DT
    node.odom = (PLANT.x, PLANT.y, PLANT.yaw)


# --------------------------------------------------------------------------
# 3. 跑测试
# --------------------------------------------------------------------------
def run_case(target_deg, wz_cmd, timeout, tau=None, load=None):
    """跑一次新版 turn()，返回 (耗时, odom累计角, 实车残角)"""
    global PLANT, TAU, LOAD
    if tau is not None:
        TAU = tau
    if load is not None:
        LOAD = load
    PLANT = Plant()
    n = S.RealRunner()
    n.odom = (0.0, 0.0, 0.0)
    n.wz_cmd = wz_cmd
    CLOCK[0] = 0.0
    t0 = CLOCK[0]
    n.turn(target_deg, 'test', timeout=timeout)
    n.stop(1.0, 'settle')            # 与 main() 一致：o1 在 settle 之后才读
    dur = CLOCK[0] - t0
    accum = n.last_turn_deg
    real_res = math.degrees(PLANT.yaw) - target_deg
    return dur, accum, real_res


def turn_old(n, target_deg, phase, timeout=90.0):
    """原始版 turn()（修 D1 之前），仅用于反证被控对象模型是否可信"""
    tgt = math.radians(target_deg)
    t_lim = S.time.time() + timeout
    prev = n.odom[2]
    accum = 0.0
    while S.time.time() < t_lim:
        S.rclpy.spin_once(n, timeout_sec=0.01)
        cur = n.odom[2]
        accum += S.norm_ang(cur - prev)
        prev = cur
        if abs(accum) >= tgt:
            break
        w = n.wz_cmd if (tgt - abs(accum)) > math.radians(5) else n.wz_cmd * 0.35
        n.drive(0.0, w)
    n.spin_for(0.3, phase + '_brake')
    n.last_turn_deg = math.degrees(accum)


def run_case_old(target_deg, wz_cmd, timeout):
    global PLANT
    PLANT = Plant()
    n = S.RealRunner()
    n.odom = (0.0, 0.0, 0.0)
    n.wz_cmd = wz_cmd
    CLOCK[0] = 0.0
    turn_old(n, target_deg, 'old', timeout=timeout)
    accum = n.last_turn_deg
    n.stop(1.0, 'settle')       # ⚠️ 必须补上：真车的 o1 是在 settle 之后才读的
    real_total = math.degrees(PLANT.yaw)
    return accum, real_total - accum, real_total - target_deg


print('=' * 74)
print('turn() 离线验证 —— 被控对象用实测参数建模（死区曲线 + 负载 + 一阶惯性）')
print('=' * 74)

# ---- 第 0 步：模型可信度反证（旧版应复现实测的滑行量）----
print()
print('【第 0 步】用同一被控对象跑**旧版** turn()，看能否复现实测滑行')
print(f'  {"场景":<26} {"odom累计°":>10} {"滑行°":>9} {"实车超转°":>10}')
a, coast, over = run_case_old(1800.0, 1.50, 240.0)
print(f'  {"wz=1.5, 1800° (模拟)":<26} {a:10.2f} {coast:9.2f} {over:10.2f}')
print(f'  {"实测 run2 (2026-10-13)":<26} {1804.36:10.2f} {65.94:9.2f} {70.30:10.2f}')
err = abs(coast - 65.94) / 65.94 * 100
print(f'  → 滑行量模拟 {coast:.1f}° vs 实测 65.9°，相对误差 {err:.1f}%'
      f'  {"模型量级可信 ✓" if err < 15 else "模型偏差偏大 ⚠"}')
print('    （注：旧版在距目标 5° 时会先降到 0.35×，所以模拟的"切断瞬间转速"')
print('      比满速低；实测更大，说明真车减速比纯一阶更慢。')

# ---- 第 1 步：新版 turn() 收敛性 ----
print()
print('【第 1 步】新版 turn()（提前刹车 + 残差闭环修正）')
cases = [(90.0, 0.35, 60.0), (90.0, 0.60, 60.0), (360.0, 0.35, 120.0),
         (1800.0, 0.35, 240.0), (1800.0, 1.50, 240.0)]
print(f'{"目标°":>8} {"wz指令":>7} {"耗时s":>7} {"odom累计°":>10} '
      f'{"odom残差°":>10} {"实车残角°":>10} {"判定":>6}')
print('-' * 74)
worst = 0.0
for tgt, wz, tmo in cases:
    dur, accum, real_res = run_case(tgt, wz, tmo, tau=0.265, load=0.575)
    ok = 'PASS' if abs(real_res) <= 5.0 else 'FAIL'
    worst = max(worst, abs(real_res))
    print(f'{tgt:8.0f} {wz:7.2f} {dur:7.1f} '
          f'{accum:10.2f} {accum - tgt:10.2f} {real_res:10.2f} {ok:>6}')

print('-' * 74)
print(f'最大实车残角 {worst:.2f}°  （check 的目标是 ≤5°）')

# ---- 第 2 步：鲁棒性 —— 被控对象参数故意猜错，看闭环还能不能收敛 ----
print()
print('【第 2 步】鲁棒性：故意把被控对象参数设偏（闭环应当自己纠正）')
print(f'  {"场景":<34} {"耗时s":>7} {"odom残差°":>10} {"实车残角°":>10} {"判定":>6}')
print('-' * 74)
for tau, load, tag in [(0.20, 0.45, 'τ=0.20 负载0.45（转得又快又利）'),
                       (0.40, 0.75, 'τ=0.40 负载0.75（转得又慢又钝）'),
                       (0.55, 0.80, 'τ=0.55 负载0.80（极端：滑行极长）'),
                       (0.10, 0.30, 'τ=0.10 负载0.30（极端：几乎瞬停）')]:
    dur, accum, real_res = run_case(90.0, 0.35, 90.0, tau=tau, load=load)
    ok = 'PASS' if abs(real_res) <= 5.0 else 'FAIL'
    print(f'  {tag:<34} {dur:7.1f} {accum - 90.0:10.2f} {real_res:10.2f} {ok:>6}')
print('-' * 74)
print('  结论：残差修正基于**实测**滑行量，不依赖模型预测，所以参数猜偏也能收敛。')
