#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_arena_map.py —— 生成 160cm×160cm 场地地图模板：
   边界（最外一圈像素）=墙(occupied=0)，内部=free(254)，其余障碍物待实测扫描后回填。

用法：
  python3 make_arena_map.py --out maps/arena_160.pgm --size 1.6 --res 0.05 --center 0 0
输出同名 .yaml（origin = 左下角世界坐标）。
"""
import argparse, os

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="输出 .pgm")
    ap.add_argument("--size", type=float, default=1.6, help="边长 m（默认 1.6 = 160cm）")
    ap.add_argument("--res", type=float, default=0.05, help="分辨率 m/px（默认 0.05）")
    ap.add_argument("--center", nargs=2, type=float, default=[0.0, 0.0], help="中心 (x y) m")
    ap.add_argument("--wall", type=int, default=1, help="边界墙厚度（像素，默认 1）")
    a = ap.parse_args()

    n = int(round(a.size / a.res))
    WALL, FREE = 0, 254
    out = bytearray([FREE]) * (n * n)
    for r in range(n):
        for c in range(n):
            if r < a.wall or r >= n - a.wall or c < a.wall or c >= n - a.wall:
                out[r * n + c] = WALL
    nx0 = a.center[0] - a.size / 2.0
    ny0 = a.center[1] - a.size / 2.0
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "wb") as f:
        f.write(f"P5\n{n} {n}\n255\n".encode())
        f.write(bytes(out))
    yaml_path = os.path.splitext(a.out)[0] + ".yaml"
    with open(yaml_path, "w") as f:
        f.write(f"image: {os.path.basename(a.out)}\n"
                f"mode: trinary\n"
                f"resolution: {a.res}\n"
                f"origin: [{nx0:.3f}, {ny0:.3f}, 0]\n"
                f"negate: 0\n"
                f"occupied_thresh: 0.65\n"
                f"free_thresh: 0.25\n")
    print(f"arena {a.size:.2f}m x {a.size:.2f}m -> {n}x{n} px @ {a.res} m/px, wall={a.wall}px")
    print(f"  origin=({nx0:.3f},{ny0:.3f})  out={a.out} + .yaml")

if __name__ == "__main__":
    main()
