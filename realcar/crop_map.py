#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""crop_map.py —— 把建好的栅格地图按「有效边界」裁剪（边界外一律置 unknown=205）。

用法：
  python3 crop_map.py --map maps/realcar_map.pgm --out maps/realcar_map_160.pgm \
                      --center 0 0 --size 2.0

--center x y  有效边界中心（地图世界坐标，m；必须现场测量）
--size L      有效边界边长（m；默认 2.0 → 200cm × 200cm）
分辨率/阈值沿用原 yaml；输出同名 .yaml，origin 按新图左下角计算。
"""
import argparse, os, re, math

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
    magic, w, h, maxv = toks[0], int(toks[1]), int(toks[2]), int(toks[3])
    return magic, w, h, maxv, bytearray(data[idx:idx + w * h])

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
    ap.add_argument("--map", required=True, help="输入 .pgm（同目录需有同名 .yaml）")
    ap.add_argument("--out", required=True, help="输出 .pgm")
    ap.add_argument("--center", nargs=2, type=float, required=True,
                    help="有效边界中心 (x y) 米，必须现场测量")
    ap.add_argument("--size", type=float, default=2.0, help="有效边界边长（米），默认 2.0")
    args = ap.parse_args()

    yaml_path = os.path.splitext(args.map)[0] + ".yaml"
    meta = read_yaml(yaml_path)
    res = meta["resolution"]
    if not math.isfinite(args.size) or args.size <= 0 or res <= 0:
        raise ValueError("size/resolution 必须为正")
    if not all(math.isfinite(v) for v in args.center) or abs(meta["origin"][2]) > 1e-9:
        raise ValueError("中心必须有限，输入地图 yaw 必须为 0")
    if not math.isclose(args.size / res, round(args.size / res), abs_tol=1e-6):
        raise ValueError("边长必须为分辨率的整数倍")
    if os.path.exists(args.out) or os.path.exists(os.path.splitext(args.out)[0] + ".yaml"):
        raise FileExistsError("输出已存在，使用新文件名保留原成果")
    ox, oy = meta["origin"][0], meta["origin"][1]
    magic, w, h, maxv, pix = read_pgm(args.map)

    n = int(round(args.size / res))
    cx, cy = args.center
    nx0 = cx - args.size / 2.0            # 新图左下角世界坐标
    ny0 = cy - args.size / 2.0
    out = bytearray([205]) * (n * n)      # 205 = unknown（trinary）

    keep = 0
    for nr in range(n):                   # nr: 0 = 顶行（y 最大）
        ny = ny0 + (n - 1 - nr + 0.5) * res
        oy_i = h - 1 - math.floor((ny - oy) / res)
        for nc in range(n):
            nx = nx0 + (nc + 0.5) * res
            ox_i = math.floor((nx - ox) / res)
            if 0 <= oy_i < h and 0 <= ox_i < w:
                v = pix[oy_i * w + ox_i]
                out[nr * n + nc] = v
                if v != 205:
                    keep += 1

    out_pgm = args.out
    os.makedirs(os.path.dirname(os.path.abspath(out_pgm)), exist_ok=True)
    with open(out_pgm, "wb") as f:
        f.write(f"P5\n{n} {n}\n255\n".encode())
        f.write(bytes(out))
    out_yaml = os.path.splitext(out_pgm)[0] + ".yaml"
    with open(out_yaml, "w") as f:
        f.write(f"image: {os.path.basename(out_pgm)}\n"
                f"mode: {meta['mode']}\n"
                f"resolution: {res}\n"
                f"origin: [{nx0:.3f}, {ny0:.3f}, 0]\n"
                f"negate: {meta['negate']}\n"
                f"occupied_thresh: {meta['occupied_thresh']}\n"
                f"free_thresh: {meta['free_thresh']}\n")
    print(f"crop {args.size:.2f}m x {args.size:.2f}m  center=({cx},{cy})  res={res}")
    print(f"  -> {n}x{n} px, origin=({nx0:.3f},{ny0:.3f}), non-unknown px={keep}")
    print(f"  -> {out_pgm}")
    print(f"  -> {out_yaml}")

if __name__ == "__main__":
    main()
