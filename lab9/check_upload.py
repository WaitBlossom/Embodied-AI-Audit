#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_upload.py —— 上传/真值就绪检查（不调用 VLM、不写计数器）。

在运行 vlm_measure.py 之前先跑这个：
  python3 check_upload.py
  python3 check_upload.py --mock   # 检查预演夹具

退出码：
  0 = 20 张图齐全、Q1 真值与 5 张 Q3 真值已写、manifest 合法；
  2 = 有缺图/缺真值/格式错误（逐条列出，不调用模型）。
"""

import argparse
import sys
from pathlib import Path

from vlm_measure import (
    DEFAULT_MANIFEST, MOCK_MANIFEST, read_manifest,
)

HERE = Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser(description="检查第9课图片与真值是否就绪")
    ap.add_argument("--manifest", default=None)
    ap.add_argument("--mock", action="store_true",
                    help="检查 预演/vlm_manifest_mock_G42.csv")
    a = ap.parse_args()
    path = a.manifest or (str(MOCK_MANIFEST) if a.mock else str(DEFAULT_MANIFEST))
    try:
        rows = read_manifest(path)
    except SystemExit as e:
        print(f"[FAIL] {e}", file=sys.stderr)
        return 2

    print(f"manifest：{path}")
    print(f"{'id':>3} {'图片':<6} {'Q1真值':<6} {'Q3对象':<6} "
          f"{'Q3真值':<6} {'YOLO':<18} 文件")
    missing = []
    blank_q1 = []
    for r in rows:
        pid = r["照片id"]
        exists = r["_path"].exists()
        if not exists:
            missing.append((pid, str(r["_path"])))
        q1 = r.get("Q1真值", "")
        if not q1:
            blank_q1.append(pid)
        print(f"{pid:>3} {'OK' if exists else 'MISS':<6} {q1 or '-':<6} "
              f"{r.get('Q3提问对象', '') or '-':<6} "
              f"{r.get('Q3真值', '') or '-':<6} "
              f"{r.get('YOLO标签', '') or '-':<18} {r['_path']}")

    q3 = [r for r in rows if r.get("Q3提问对象", "").strip()]
    print(f"\n图片：{len(rows) - len(missing)}/20 就绪；Q1真值："
          f"{len(rows) - len(blank_q1)}/20；Q3：{len(q3)}/5")
    if missing:
        print("\n缺图（待上传）：", file=sys.stderr)
        for pid, p in missing:
            print(f"  - {pid}: {p}", file=sys.stderr)
        print(f"\n请把图片放到 {HERE / 'images/inbox'}/，"
              "文件名与 manifest 一致。", file=sys.stderr)
    if blank_q1:
        print("\n缺 Q1真值（先看图写人数，再调用 VLM）："
              + "、".join(blank_q1), file=sys.stderr)
    if len(q3) != 5:
        print(f"\nQ3 应恰好 5 张，当前 {len(q3)} 张。", file=sys.stderr)
    if missing or blank_q1 or len(q3) != 5:
        print("\n[FAIL] 尚未就绪；不要运行 vlm_measure.py。", file=sys.stderr)
        return 2
    print("\n[OK] 已就绪，可以运行 vlm_measure.py（先确认密钥已 source）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
