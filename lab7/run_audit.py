#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_audit.py —— 第7课随机性审计：2 条指令 × 2 档温度 × 10 次。
只比工具名序列；一致率 = 最常见序列出现次数 / 10；参数差异记变体。
产出：《随机性审计表》CSV + 原始序列日志 audit_<指令id>_<温度>.log。

用法：
  python run_audit.py --group 4 --self-instruction "去拿个杯子"
  python run_audit.py --group 4 --self-instruction "去拿个杯子" --iterations 10 --temperatures 0.2 0.8"""

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

from llm_planner import get_client, plan, parse_message, resolve_map_path
from tools import build_world_state

COMMON_INSTRUCTION = "到桌子那，看看上面有什么"   # 公共指令，全班统一，一字不改


def run_batch(client, world_state, instruction, temperature, n):
    """同一指令同温度跑 n 次，返回工具名序列列表（拒绝记为空序列，保证每次都留痕）。"""
    seqs = []
    for i in range(1, n + 1):
        parsed = parse_message(plan(client, instruction, world_state, temperature))
        seqs.append(parsed["tool_names"])
        shown = "→".join(parsed["tool_names"]) if parsed["tool_names"] else "(拒绝)"
        print(f"  [{i:>2}] {shown}")
    return seqs


def audit(seqs):
    """统计一致率、变体数、最离谱样本（与最常见序列差异最大的一条）。"""
    counter = Counter(tuple(s) for s in seqs)
    mode_seq, mode_count = counter.most_common(1)[0]
    consistency = mode_count / len(seqs)
    variants = len(counter)

    def diff(s):
        return sum(1 for a, b in zip(s, mode_seq) if a != b) + abs(len(s) - len(mode_seq))

    outliers = [s for s in seqs if tuple(s) != mode_seq]
    worst = max(outliers, key=diff) if outliers else None
    return consistency, variants, worst


def main():
    ap = argparse.ArgumentParser(description="第7课随机性审计")
    ap.add_argument("--group", default="", help="组号（用于日志文件名与语义地图自动发现）")
    ap.add_argument("--map", default=None, help="semantic_map json 路径")
    ap.add_argument("--self-instruction", default=None, help="自选指令（一字不改、一次定稿）")
    ap.add_argument("--iterations", type=int, default=10, help="每档次数（默认 10）")
    ap.add_argument("--temperatures", nargs="+", type=float, default=[0.2, 0.8], help="温度档（默认 0.2 0.8）")
    ap.add_argument("--out", default="随机性审计表.csv", help="审计表输出路径")
    a = ap.parse_args()

    if not a.self_instruction:
        sys.exit("请通过 --self-instruction 指定自选指令（一字不改、一次定稿）。")

    client = get_client()
    world_state = build_world_state(resolve_map_path(a.group, a.map))
    instructions = [("公共", COMMON_INSTRUCTION), ("自选", a.self_instruction)]
    suffix = f"_{a.group}" if a.group else ""

    rows = []
    for label, ins in instructions:
        for t in a.temperatures:
            print(f"[{label}] 温度 {t}：")
            seqs = run_batch(client, world_state, ins, t, a.iterations)
            consistency, variants, worst = audit(seqs)

            rows.append({
                "指令": label,
                "温度": t,
                "步骤序列1-10": " | ".join("→".join(s) if s else "拒绝" for s in seqs),
                "一致率": round(consistency, 3),
                "变体数": variants,
                "最离谱样本": "→".join(worst) if worst else "—",
            })

            # 原始序列日志（可复算）
            log_id = "common" if label == "公共" else "self"
            log_path = Path(f"audit_{log_id}_{t}{suffix}.log")
            with open(log_path, "w", encoding="utf-8") as f:
                for i, s in enumerate(seqs, 1):
                    f.write(f"{i}\t{'→'.join(s) if s else '拒绝'}\n")
            print(f"  一致率={consistency:.2f} 变体数={variants} "
                  f"最离谱={'→'.join(worst) if worst else '无'}  ->  {log_path}")

    with open(a.out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["指令", "温度", "步骤序列1-10", "一致率", "变体数", "最离谱样本"])
        w.writeheader()
        w.writerows(rows)
    print(f"\n《随机性审计表》已写入 {a.out}")


if __name__ == "__main__":
    main()
