#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""resample_map.py —— 把栅格地图重采样到新的分辨率（trinary：0 占用 / 254 空闲 / 205 未知）。

用法示例（0.03 → 0.05，供 README_NAVIGATION 的 2m×2m/40×40 裁剪流程使用）：
  python3 resample_map.py --in maps/realcar_map.pgm --out maps/realcar_map_005.pgm --res 0.05

每个输出栅格（边长 new_res）覆盖源图一块区域：
  区域内有任一占用像素 → 占用；否则有任一空闲像素 → 空闲；否则未知。
输出 origin 对齐到新栅格网格（向外取整）。PGM 约定：row 0 = y 最大（顶行）。
"""
import argparse
import math
import os
import re


def read_pgm(path):
    data = open(path, "rb").read()
    idx, toks = 0, []
    while len(toks) < 4:
        while data[idx:idx + 1].isspace():
            idx += 1
        if data[idx:idx + 1] == b"#":
            while data[idx:idx + 1] != b"\n":
                idx += 1
            continue
        s = idx
        while not data[idx:idx + 1].isspace():
            idx += 1
        toks.append(data[s:idx])
    idx += 1
    w, h, maxv = int(toks[1]), int(toks[2]), int(toks[3])
    return w, h, maxv, bytearray(data[idx:idx + w * h])


def read_yaml(path):
    txt = open(path).read()

    def g(key, default=None):
        m = re.search(rf"^{key}\s*:\s*(.+)$", txt, re.M)
        return m.group(1).strip() if m else default

    origin = [float(x) for x in re.findall(r"[-+]?\d*\.?\d+", g("origin", "[0,0,0]"))]
    return {
        "mode": g("mode", "trinary"),
        "resolution": float(g("resolution", 0.05)),
        "origin": origin,
        "negate": int(g("negate", 0)),
        "occupied_thresh": float(g("occupied_thresh", 0.65)),
        "free_thresh": float(g("free_thresh", 0.25)),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--res", type=float, required=True, help="输出分辨率 m/格")
    a = ap.parse_args()

    yaml_path = os.path.splitext(a.inp)[0] + ".yaml"
    meta = read_yaml(yaml_path)
    res = meta["resolution"]
    ox, oy = meta["origin"][0], meta["origin"][1]
    w, h, maxv, pix = read_pgm(a.inp)
    nr = a.res
    if nr <= 0 or abs(meta["origin"][2]) > 1e-9:
        raise ValueError("resolution 必须为正，且只支持 yaw=0 的地图")
    if os.path.exists(a.out) or os.path.exists(os.path.splitext(a.out)[0] + ".yaml"):
        raise FileExistsError("输出已存在，使用新文件名保留原成果")

    x0 = math.floor(ox / nr) * nr
    y0 = math.floor(oy / nr) * nr
    x1 = math.ceil((ox + w * res) / nr) * nr
    y1 = math.ceil((oy + h * res) / nr) * nr
    nw = int(round((x1 - x0) / nr))
    nh = int(round((y1 - y0) / nr))

    out = bytearray([205]) * (nw * nh)
    for row in range(nh):                 # row 0 = 顶行（y 最大）
        yb = y0 + (nh - row) * nr         # 该输出格 y 上界
        ya = yb - nr                      # y 下界
        # 源图 row r：y in [oy+(h-1-r)*res, oy+(h-r)*res)
        ra = h - (yb - oy) / res          # 对应的最小源 row（y 越大 row 越小）
        rb = h - (ya - oy) / res
        ia = max(0, int(math.floor(ra + 1e-9)))
        ib = min(h, int(math.ceil(rb - 1e-9)))
        for col in range(nw):
            xa = x0 + col * nr
            xb = xa + nr
            ja = max(0, int(math.floor((xa - ox) / res + 1e-9)))
            jb = min(w, int(math.ceil((xb - ox) / res - 1e-9)))
            occ = free = False
            for r in range(ia, ib):
                base = r * w
                for c in range(ja, jb):
                    v = pix[base + c]
                    if v < 100:
                        occ = True
                    elif v >= 245:
                        free = True
            if occ:
                out[row * nw + col] = 0
            elif free:
                out[row * nw + col] = 254

    with open(a.out, "wb") as f:
        f.write(f"P5\n{nw} {nh}\n255\n".encode())
        f.write(bytes(out))
    out_yaml = os.path.splitext(a.out)[0] + ".yaml"
    with open(out_yaml, "w") as f:
        f.write(f"image: {os.path.basename(a.out)}\nmode: {meta['mode']}\nresolution: {nr}\n"
                f"origin: [{x0:.3f}, {y0:.3f}, 0]\nnegate: {meta['negate']}\n"
                f"occupied_thresh: {meta['occupied_thresh']}\nfree_thresh: {meta['free_thresh']}\n")
    occ_n = sum(1 for v in out if v == 0)
    free_n = sum(1 for v in out if v == 254)
    print(f"resample {a.inp} ({w}x{h} @ {res}) -> {a.out} ({nw}x{nh} @ {nr}, origin=({x0:.3f},{y0:.3f})) occ={occ_n} free={free_n}")


if __name__ == "__main__":
    main()
