#!/usr/bin/env python3
"""sim2real_sim.py — 孪生侧(Embodied-SimLite)闭环执行标准序列，记录真值与里程计

序列（目标量，闭环）：
  1) 直行 1.00 m
  2) 停   1.0 s
  3) 左转 90.0°
  4) 直行 0.50 m

控制：孪生侧用**真值**闭环（绿轨迹），实车侧用**里程计**闭环（红轨迹）→ 二者对比即 Sim-to-Real 差异。
记录：真值 (x,y,yaw) + 里程计 (ox,oy,oyaw)

用法：python3 sim2real_sim.py <输出json>
"""
import json
import math
import sys
import time

import websocket

WS_URL = "ws://localhost:8000/ws/simulation"

# ---- 目标量与速度限幅（与实车侧一致）----
TARGET_FWD1 = 1.00   # m
TARGET_STOP = 1.0    # s
TARGET_TURN = 90.0   # deg
TARGET_FWD2 = 0.50   # m

VX = 0.35            # 线速度限幅（标称）
WZ = 0.60            # 角速度限幅（标称）
BOOST = 2.0
SCALE_V = 3.0
SCALE_W = 1.5

SLOW_ZONE = 0.08     # 距目标进入减速区


def to_lr(vx, wz):
    """标称速度 → 左右轮力（与 sim_ros2_bridge.process_cmd 一致）"""
    boost = BOOST if vx > 0.01 else 1.0
    v = vx * SCALE_V * boost
    w = wz * SCALE_W
    return v - w, v + w


def norm_ang(a):
    while a > math.pi:
        a -= 2 * math.pi
    while a < -math.pi:
        a += 2 * math.pi
    return a


class SimRunner:
    def __init__(self):
        self.ws = websocket.WebSocket()
        self.ws.connect(WS_URL, timeout=5)
        self.latest = {}
        self.traj = []

    def recv_latest(self):
        self.ws.settimeout(0.001)
        while True:
            try:
                self.latest.update(json.loads(self.ws.recv()))
            except Exception:
                break

    def send(self, vx, wz):
        left, right = to_lr(vx, wz)
        self.ws.send(json.dumps({"left": left, "right": right}))

    def pose(self):
        """真值 (x,y,yaw)"""
        d = self.latest
        return d.get("x", 0.0), d.get("y", 0.0), d.get("yaw", 0.0)

    def odom(self):
        d = self.latest
        return d.get("ox", 0.0), d.get("oy", 0.0), d.get("oyaw", 0.0)

    def log(self, phase, t0):
        x, y, yaw = self.pose()
        ox, oy, oyaw = self.odom()
        self.traj.append({"t": round(time.time() - t0, 3), "phase": phase,
                          "x": x, "y": y, "yaw": yaw,
                          "ox": ox, "oy": oy, "oyaw": oyaw})

    def go_straight(self, target, phase, t0, timeout=20.0):
        x0, y0, _ = self.pose()
        t_lim = time.time() + timeout
        while time.time() < t_lim:
            x, y, _ = self.pose()
            d = math.hypot(x - x0, y - y0)
            if d >= target:
                break
            v = VX if (target - d) > SLOW_ZONE else VX * 0.35
            self.send(v, 0.0)
            self.recv_latest()
            self.log(phase, t0)
            time.sleep(1 / 30.0)
        # 刹车
        for _ in range(10):
            self.send(0.0, 0.0)
            self.recv_latest()
            self.log(phase + "_brake", t0)
            time.sleep(1 / 30.0)

    def turn(self, target_deg, phase, t0, timeout=20.0):
        _, _, y0 = self.pose()
        tgt = math.radians(target_deg)
        t_lim = time.time() + timeout
        while time.time() < t_lim:
            _, _, yaw = self.pose()
            dy = norm_ang(yaw - y0)
            if abs(dy) >= tgt:
                break
            w = WZ if (tgt - abs(dy)) > math.radians(5) else WZ * 0.35
            self.send(0.0, w)
            self.recv_latest()
            self.log(phase, t0)
            time.sleep(1 / 30.0)
        for _ in range(10):
            self.send(0.0, 0.0)
            self.recv_latest()
            self.log(phase + "_brake", t0)
            time.sleep(1 / 30.0)

    def wait(self, dur, phase, t0):
        t_end = time.time() + dur
        while time.time() < t_end:
            self.send(0.0, 0.0)
            self.recv_latest()
            self.log(phase, t0)
            time.sleep(1 / 30.0)


def main():
    out_path = sys.argv[1] if len(sys.argv) > 1 else "/tmp/sim_run.json"
    r = SimRunner()

    # 等首帧
    r.ws.settimeout(3)
    r.latest.update(json.loads(r.ws.recv()))
    t0 = time.time()

    x0, y0, yaw0 = r.pose()
    ox0, oy0, oyaw0 = r.odom()
    print(f"[sim] start truth=({x0:.3f},{y0:.3f},{math.degrees(yaw0):.1f}deg) "
          f"odom=({ox0:.3f},{oy0:.3f},{math.degrees(oyaw0):.1f}deg)")

    r.go_straight(TARGET_FWD1, "fwd1", t0)     # 1) 直行 1.0 m
    r.wait(TARGET_STOP, "stop", t0)            # 2) 停 1 s
    r.turn(TARGET_TURN, "turn", t0)            # 3) 左转 90°
    r.go_straight(TARGET_FWD2, "fwd2", t0)     # 4) 直行 0.5 m
    r.wait(1.0, "settle", t0)                  # 稳定

    x1, y1, yaw1 = r.pose()
    ox1, oy1, oyaw1 = r.odom()

    result = {
        "side": "sim",
        "target": {"fwd1_m": TARGET_FWD1, "stop_s": TARGET_STOP,
                   "turn_deg": TARGET_TURN, "fwd2_m": TARGET_FWD2},
        "vlimit": {"vx": VX, "wz": WZ},
        "start": {"truth": {"x": x0, "y": y0, "yaw": yaw0},
                  "odom": {"x": ox0, "y": oy0, "yaw": oyaw0}},
        "end_truth": {"x": x1, "y": y1, "yaw": yaw1},
        "end_odom": {"x": ox1, "y": oy1, "yaw": oyaw1},
        "truth_disp": {
            "dx": x1 - x0, "dy": y1 - y0,
            "dist": math.hypot(x1 - x0, y1 - y0),
            "dyaw_deg": math.degrees(norm_ang(yaw1 - yaw0)),
        },
        "odom_disp": {
            "dx": ox1 - ox0, "dy": oy1 - oy0,
            "dist": math.hypot(ox1 - ox0, oy1 - oy0),
            "dyaw_deg": math.degrees(norm_ang(oyaw1 - oyaw0)),
        },
        "duration_s": round(time.time() - t0, 2),
        "traj": r.traj,
    }

    with open(out_path, "w") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    print(f"[sim] end   truth=({x1:.3f},{y1:.3f},{math.degrees(yaw1):.1f}deg) "
          f"odom=({ox1:.3f},{oy1:.3f},{math.degrees(oyaw1):.1f}deg)")
    print(f"[sim] 真值位移: {result['truth_disp']['dist']:.3f} m, "
          f"转角 {result['truth_disp']['dyaw_deg']:.2f}°")
    print(f"[sim] 里程计位移: {result['odom_disp']['dist']:.3f} m, "
          f"转角 {result['odom_disp']['dyaw_deg']:.2f}°")
    print(f"[sim] 耗时 {result['duration_s']}s → {out_path}")
    r.ws.close()


if __name__ == "__main__":
    main()
