#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_map_from_history.py —— 根据建图历史快照确定障碍物位置/大小，生成干净静态地图。

输入：slam 地图快照（如 maps/realcar_map_latest.pgm/.yaml）
处理：
  1. 对 occupied 像素做 8 邻域连通分量 → 把间距 ≤ 2 像素(0.1m) 的合并（膨胀-连通）→ 障碍物簇；
  2. 过滤 < MIN_PX 像素的零散噪点；
  3. 每个障碍物给出中心 (x,y)、尺寸 (长×宽 m)、包围盒；
  4. 生成干净地图：slam 的 free 保留、障碍物按原像素保留、其余 unknown；
输出：maps/realcar_map_clean.pgm/.yaml、maps/obstacles_from_history.csv、maps/obstacles_from_history.md
"""
import argparse, csv, math, os
from pathlib import Path

import numpy as np

def load_pgm(path):
    d = open(path, "rb").read(); i = 0; t = []
    while len(t) < 4:
        while d[i:i+1].isspace(): i += 1
        if d[i:i+1] == b"#":
            while d[i:i+1] != b"\n": i += 1
            continue
        s = i
        while not d[i:i+1].isspace(): i += 1
        t.append(d[s:i])
    i += 1
    w, h = int(t[1]), int(t[2])
    return w, h, np.frombuffer(d[i:i+w*h], dtype=np.uint8).reshape(h, w).copy()

def load_yaml(path):
    meta = {}
    for line in open(path):
        if ":" in line:
            k, v = line.split(":", 1); meta[k.strip()] = v.strip()
    res = float(meta["resolution"])
    origin = [float(x) for x in meta["origin"].strip("[]").split(",")]
    return res, origin

def dilate(mask, r):
    out = mask.copy()
    for _ in range(r):
        m = out.copy()
        m[1:, :] |= out[:-1, :]; m[:-1, :] |= out[1:, :]
        m[:, 1:] |= out[:, :-1]; m[:, :-1] |= out[:, 1:]
        m[1:, 1:] |= out[:-1, :-1]; m[:-1, :-1] |= out[1:, 1:]
        m[1:, :-1] |= out[:-1, 1:]; m[:-1, 1:] |= out[1:, :-1]
        out = m
    return out

def components(mask):
    h, w = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    comps = []
    for r in range(h):
        for c in range(w):
            if mask[r, c] and not seen[r, c]:
                st = [(r, c)]; seen[r, c] = True; pts = []
                while st:
                    rr, cc = st.pop(); pts.append((rr, cc))
                    for dr in (-1, 0, 1):
                        for dc in (-1, 0, 1):
                            nr, nc = rr + dr, cc + dc
                            if 0 <= nr < h and 0 <= nc < w and mask[nr, nc] and not seen[nr, nc]:
                                seen[nr, nc] = True; st.append((nr, nc))
                comps.append(pts)
    return comps

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-pgm", default="maps/realcar_map_latest.pgm")
    ap.add_argument("--out-pgm", default="maps/realcar_map_clean.pgm")
    ap.add_argument("--merge-px", type=int, default=0, help="相邻像素合并半径（px）；0=按 8 邻域分块（物体级）")
    ap.add_argument("--min-px", type=int, default=3, help="小于此像素数的簇视为噪点")
    a = ap.parse_args()
    base = Path(a.in_pgm).resolve().parent
    in_pgm = Path(a.in_pgm); in_yaml = in_pgm.with_suffix(".yaml")
    out_pgm = Path(a.out_pgm); out_yaml = out_pgm.with_suffix(".yaml")
    w, h, img = load_pgm(str(in_pgm))
    res, origin = load_yaml(str(in_yaml))
    ox, oy = origin[0], origin[1]
    def wxy(r, c): return ox + c * res, oy + ((h - 1 - r) * res)

    occ = img < 100
    free = img >= 245
    # 膨胀-连通：把距离 ≤ merge_px 的 occupied 像素合并成同一簇；归属回原始 occupied 像素
    merged = dilate(occ, a.merge_px)
    raw_comps = components(merged)
    comps = []
    for pts in raw_comps:
        orig = [(r, c) for r, c in pts if occ[r, c]]
        if len(orig) >= a.min_px:
            comps.append(orig)
    comps.sort(key=lambda p: -len(p))

    rows = []
    clean_occ = np.zeros_like(occ, dtype=bool)
    for idx, pts in enumerate(comps):
        xs = [wxy(r, c)[0] for r, c in pts]; ys = [wxy(r, c)[1] for r, c in pts]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        sx, sy = x1 - x0 + res, y1 - y0 + res
        rows.append({"id": idx + 1, "pixels": len(pts), "cx": round(cx, 3), "cy": round(cy, 3),
                     "size_x": round(sx, 2), "size_y": round(sy, 2),
                     "x_min": round(x0, 3), "x_max": round(x1, 3),
                     "y_min": round(y0, 3), "y_max": round(y1, 3)})
        for r, c in pts:
            clean_occ[r, c] = True

    # 干净地图：free 保留、障碍保留、其余 unknown(205)
    out = np.full_like(img, 205)
    out[free] = 254
    out[clean_occ] = 0
    with open(out_pgm, "wb") as f:
        f.write(f"P5\n{w} {h}\n255\n".encode()); f.write(out.tobytes())
    with open(out_yaml, "w") as f:
        f.write(f"image: {out_pgm.name}\nmode: trinary\nresolution: {res}\n"
                f"origin: [{ox:.3f}, {oy:.3f}, 0]\nnegate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.25\n")

    csv_path = base / "obstacles_from_history.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["id"])
        wr.writeheader(); wr.writerows(rows)
    md_path = base / "obstacles_from_history.md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("# 根据建图历史确定的障碍物（位置 / 大小）\n\n")
        f.write(f"- 输入快照：`{in_pgm.name}`（{w}×{h} @ {res} m, origin=({ox:.2f},{oy:.2f})）\n")
        f.write(f"- 合并半径 {a.merge_px}px≈{a.merge_px*res:.2f}m，丢弃 <{a.min_px}px 噪点；原始 occupied {int(occ.sum())}px → 障碍物 {len(rows)} 个（{int(clean_occ.sum())}px）\n")
        f.write(f"- 输出地图：`{out_pgm.name}` / `{out_yaml.name}`；明细 `{csv_path.name}`\n\n")
        f.write("| # | 中心 (x,y) m | 大小 (x×y) m | 像素 | 范围 x | 范围 y |\n|---|---|---|---|---|---|\n")
        for r in rows:
            f.write(f"| {r['id']} | ({r['cx']:+.2f}, {r['cy']:+.2f}) | {r['size_x']:.2f} × {r['size_y']:.2f} | {r['pixels']} | [{r['x_min']:.2f},{r['x_max']:.2f}] | [{r['y_min']:.2f},{r['y_max']:.2f}] |\n")

    print(f"map {w}x{h} @ {res} origin=({ox:.2f},{oy:.2f})  occ={int(occ.sum())} free={int(free.sum())}")
    print(f"obstacles: {len(rows)} (dropped {len(raw_comps)-len(comps)} noise comps, clean_occ={int(clean_occ.sum())}px)")
    for r in rows[:25]:
        print(f"  #{r['id']:2d} center=({r['cx']:+.2f},{r['cy']:+.2f}) size={r['size_x']:.2f}x{r['size_y']:.2f}m px={r['pixels']}")
    print(f"out: {out_pgm} + {out_yaml} + {csv_path} + {md_path}")

if __name__ == "__main__":
    main()
