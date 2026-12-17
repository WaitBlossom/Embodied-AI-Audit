#!/usr/bin/env python3
"""calib_calc.py — 有效轮距标定计算（实验 2-2 步骤 2）

公式：有效轮距 = 图纸轮距 × 指令角 ÷ 实测角

用法：
  # 方式1：直接给角度
  python3 calib_calc.py --odom 1800 --real 1636

  # 方式2：从执行器输出的 json 读取里程计角，实测角人工输入
  python3 calib_calc.py --json /home/lr/sim2real/hw_calib_1201.json --real 1636

  # 方式3（推荐）：turn() 修好滑行后闭环到 odom，现场只需量**残角**
  python3 calib_calc.py --json calib.json --residual +7.5

说明：
  · 里程计角 = 固件按图纸轮距推算的累计转角（执行器 turn_accum_deg）
  · 实测角   = 现场量角器/记号法测得的真实转角（真值）
  · 若有效轮距 > 图纸轮距 → 实测角 < 里程计角 → 车"转不够"
"""
import argparse
import json
import sys

DRAWING_WHEEL_BASE = 0.31   # 图纸轮距 (m)，与 main.c CAR_WHEEL_BASE 一致


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--odom', type=float, help='里程计累计转角 (度)')
    ap.add_argument('--real', type=float,
                    help='实测**总**转角 (度，现场量)')
    ap.add_argument('--residual', type=float,
                    help='实测**残角** (度，带符号，相对起始标记)。'
                         '与 --real 二选一：总转角 = round(odom/360)×360 + 残角。'
                         'turn() 修好滑行后闭环到 odom，整圈数一定是 5，量残角即可。')
    ap.add_argument('--json', type=str, help='执行器输出的 json（取 turn_accum_deg）')
    ap.add_argument('--w-drawing', type=float, default=DRAWING_WHEEL_BASE,
                    help=f'图纸轮距 m（默认 {DRAWING_WHEEL_BASE}）')
    args = ap.parse_args()

    if args.real is None and args.residual is None:
        ap.error('需要 --real（总转角）或 --residual（残角）')

    odo = args.odom
    if args.json:
        try:
            d = json.load(open(args.json))
            odo = abs(d.get('odom_disp', {}).get('turn_accum_deg',
                        d.get('odom_disp', {}).get('dyaw_deg', 0.0)))
            print(f"[json] 里程计累计转角 = {odo:.2f}°  (来自 {args.json})")
        except Exception as e:
            print(f"读取 json 失败: {e}"); sys.exit(1)

    if odo is None:
        print("需要 --odom 或 --json 提供里程计转角"); sys.exit(1)

    if args.residual is not None:
        turns = round(abs(odo) / 360.0)
        real = turns * 360.0 + args.residual
        print(f"[残角] 整圈数取 {turns} 圈 → 实测总转角 = "
              f"{turns}×360 + ({args.residual:+.2f}) = {real:.2f}°")
    else:
        real = abs(args.real)
    if real < 1.0:
        print("实测角过小，无法计算比值"); sys.exit(1)

    w_eff = args.w_drawing * abs(odo) / real
    ratio = abs(odo) / real

    print()
    print("=========== 有效轮距标定 ===========")
    print(f"  图纸轮距   W_drawing = {args.w_drawing:.4f} m")
    print(f"  里程计转角           = {abs(odo):.2f}°")
    print(f"  实测转角   θ_real    = {real:.2f}°")
    print(f"  角速度比   (odom/real) = {ratio:.4f}")
    print(f"  ─────────────────────────────────")
    print(f"  有效轮距   W_eff = {args.w_drawing} × {abs(odo):.2f} / {real:.2f}")
    print(f"                    = {w_eff:.4f} m")
    print()
    if ratio > 1.02:
        print(f"  → 有效轮距 > 图纸轮距（车转不够），回填 CAR_WHEEL_BASE = {w_eff:.4f}f")
    elif ratio < 0.98:
        print(f"  → 有效轮距 < 图纸轮距（车转过多），回填 CAR_WHEEL_BASE = {w_eff:.4f}f")
    else:
        print("  → 与图纸值接近（误差 <2%），可不回填")
    print()
    print("  回填位置：s2_esp32_usb/main/main.c 的 CAR_WHEEL_BASE")
    print("  重烧：    bash /home/lr/ProjectLab/lab2/scripts/build_flash.sh")
    print("  复测：    python3 /home/lr/sim2real/sim2real_real.py "
          "--mode check --turn-deg 90   （目标 90° 误差 ≤5°）")


if __name__ == '__main__':
    main()
