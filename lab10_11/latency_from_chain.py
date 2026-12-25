#!/usr/bin/env python3
"""latency_from_chain.py —— 第11课延迟打点工具（T11 P14/P20 口径）

用法：
    python3 latency_from_chain.py chain.jsonl            # A|B|C|总 逐 run ＋ 中位数
    python3 latency_from_chain.py chain.jsonl --raw      # 打印每行 type/ts 供人工相减对账
    python3 latency_from_chain.py chain.jsonl --json     # 机器可读输出（单行 JSON）

口径（T11 P9 六站）：
    A  LLM 往返      instruction → plan
    B  审计层        plan → audit
    C  Nav2 起步     audit → 首个 exec（⚠️ 本组 exec 事件＝执行结果时刻，
       如需"起步"时刻须在 agent_serve 增加 exec_start 事件后重算，见 TODO）
    总               instruction → 首个 exec（首动作）
    completion        instruction → report（整个任务完成，供参考）

规则：每 run 取各类型第一条；instruction 开新 run、report 收尾；
      chain_error/bridge/offline/online 行不参与分段。
来源标注：本工具为自写（课程工具此前不在盘，2026-12-17 补）。
"""
import json
import sys
from pathlib import Path

SEG_KEYS = ("plan", "audit", "exec", "report")


def parse_chain(path: Path):
    rows = []
    with path.open(encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as e:
                print(f"[warn] 第 {i} 行非 JSON：{e}", file=sys.stderr)
                continue
            rows.append((i, row))
    return rows


def build_runs(rows):
    """instruction 开新 run；plan/audit/exec/report 各取第一条；report 收尾。"""
    runs, cur = [], None
    for lineno, row in rows:
        t = row.get("type")
        if t == "instruction":
            if cur is not None:
                runs.append(cur)
            cur = {"instruction": (lineno, row["ts"]), "plan": None, "audit": None,
                   "exec": None, "report": None, "text": row.get("text", "")[:24]}
        elif t in SEG_KEYS and cur is not None:
            if cur[t] is None:
                cur[t] = (lineno, row["ts"])
            if t == "report" and cur["plan"] is not None:
                runs.append(cur)
                cur = None
    if cur is not None:
        runs.append(cur)
    return runs


def ms(a, b):
    return round((b - a) * 1000, 1)


def main():
    args = [a for a in sys.argv[1:] if a != "--raw" and a != "--json"]
    raw = "--raw" in sys.argv
    as_json = "--json" in sys.argv
    if len(args) != 1:
        print(__doc__.strip().split("\n")[1])
        sys.exit(2)
    path = Path(args[0])
    if not path.exists():
        print(f"文件不存在：{path}")
        sys.exit(1)

    rows = parse_chain(path)
    if raw:
        for lineno, row in rows:
            extra = row.get("text") or row.get("bad_ts") or ""
            print(f"{lineno:>5}  {row.get('type'):<12} ts={row.get('ts'):.6f}  {extra}")
        sys.exit(0)

    runs = build_runs(rows)
    out = []
    print(f"{'run':<4}{'指令':<26}{'A_ms':>9}{'B_ms':>9}{'C_ms':>9}{'总_ms':>9}{'完成_ms':>9}")
    for n, r in enumerate(runs, 1):
        if not (r["instruction"] and r["plan"]):
            out.append({"run": n, "text": r["text"], "skip": "无 plan"})
            print(f"{n:<4}{r['text']:<26}{'—':>9}  （无 plan，跳过）")
            continue
        ins_t = r["instruction"][1]
        a = ms(ins_t, r["plan"][1]) if r["plan"] else None
        b = ms(r["plan"][1], r["audit"][1]) if r["audit"] else None
        c = ms(r["audit"][1], r["exec"][1]) if r["exec"] else None
        total = ms(ins_t, r["exec"][1]) if r["exec"] else None
        comp = ms(ins_t, r["report"][1]) if r["report"] else None
        out.append({"run": n, "text": r["text"], "A_ms": a, "B_ms": b, "C_ms": c,
                    "total_ms": total, "completion_ms": comp,
                    "lines": {k: v[0] if v else None for k, v in r.items()
                              if k in ("instruction", "plan", "audit", "exec", "report")}})
        f = lambda x: f"{x:.1f}" if x is not None else "—"
        print(f"{n:<4}{r['text']:<26}{f(a):>9}{f(b):>9}{f(c):>9}{f(total):>9}{f(comp):>9}")

    valid = [o for o in out if o.get("total_ms") is not None]
    if len(valid) >= 3:
        med = {}
        for key in ("A_ms", "B_ms", "C_ms", "total_ms", "completion_ms"):
            vals = sorted(o[key] for o in valid if o.get(key) is not None)
            med[key] = round(vals[len(vals) // 2], 1) if vals else None
        print(f"\n有效 run {len(valid)} 个，中位数：A={med['A_ms']} ms  B={med['B_ms']} ms  "
              f"C={med['C_ms']} ms  总={med['total_ms']} ms  完成={med['completion_ms']} ms")
        print("注：总中位数独立计算（非 A/B/C 中位数相加）；人工对账用 --raw 抄四行 ts 相减（J3）")
        out.append({"median": med})
    else:
        print(f"\n有效 run 仅 {len(valid)} 个（需 ≥3 才报中位数；失败/缺段 run 不混入）")
    if as_json:
        print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
