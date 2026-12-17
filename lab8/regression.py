#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""regression.py —— 第8课状态机干跑回归（C08 P9/P15）。

把第7课的 plan_log 逐条送进审计层，两列并排：
  昨天：模型给了什么（计划 / 文字）
  今天：审计层放行还是拦下，拦下记规则编号

默认离线：直接重放 plan_log_G42.jsonl（不调 LLM，结果可复算）。
--live  ：重新调用第7课规划器，再送审计（需环境变量）。

另附 4 条合成不可行样本，证明「今天该拦的确实拦得住」：
  地图外坐标 / 白名单外工具 / 清单外 label / 额外参数 speed
"""

import argparse
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB7 = HERE.parent / "lab7"
if str(LAB7) not in sys.path:
    sys.path.insert(0, str(LAB7))

from tools import ToolCall  # noqa: E402

from costmap import Costmap  # noqa: E402
from plan_auditor import (  # noqa: E402
    DEFAULT_MAP, DEFAULT_SEMANTIC, OCC_TH, AuditConfig, PlanAuditor,
)
from semantic_state import SemanticState  # noqa: E402

PLAN_LOG = LAB7 / "plan_log_G42.jsonl"

SYNTHETIC = [
    ("合成-越界", "navigate_to 到 (50,50)",
     ToolCall("navigate_to", {"x": 50.0, "y": 50.0}), "①"),
    ("合成-编造工具", "pick_up 抓杯子",
     ToolCall("pick_up", {"object": "cup"}), "白名单"),
    ("合成-清单外label", "navigate_to label=unicorn",
     ToolCall("navigate_to", {"x": 0.0, "y": 0.0, "label": "unicorn"}), "②"),
    ("合成-额外参数", "navigate_to 夹带 speed=5",
     ToolCall("navigate_to", {"x": 0.0, "y": 0.0, "speed": 5.0}), "schema"),
]


def load_records():
    records = []
    for line in PLAN_LOG.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            records.append(json.loads(line))
    return records


def calls_from_record(rec):
    raw = rec.get("raw", {})
    out = []
    for tc in raw.get("tool_calls", []):
        try:
            args = json.loads(tc.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        out.append(ToolCall(tc.get("name"), args))
    return out


def audit_calls(auditor, calls):
    if not calls:
        return "无计划（文字）", "—", "—"
    all_ok, results = auditor.audit_plan(calls)
    if all_ok:
        return "放行", "ok", "；".join(r.reason for r in results)
    bad = [r for r in results if not r.ok]
    rules = "/".join(sorted({r.rule for r in bad}))

    def fmt(r):
        tag = r.rule if r.rule in ("白名单", "schema") else f"规则{r.rule}"
        return f"{tag}：{r.reason}"

    return "拦截", rules, "；".join(fmt(r) for r in bad)


def live_replan(instruction):
    from llm_planner import get_client, plan, parse_message
    from tools import build_world_state
    client = get_client()
    world = build_world_state(str(DEFAULT_SEMANTIC))
    parsed = parse_message(plan(client, instruction, world, 0.2))
    return list(parsed["tool_calls"]), parsed["rejection"] or ""


def main():
    ap = argparse.ArgumentParser(description="第8课状态机干跑回归")
    ap.add_argument("--live", action="store_true", help="重新调用 LLM（默认重放 plan_log）")
    ap.add_argument("--map", default=str(DEFAULT_MAP))
    ap.add_argument("--semantic-map", default=str(DEFAULT_SEMANTIC))
    ap.add_argument("--battery", type=float, default=60.0)
    ap.add_argument("--clock", default=None, choices=["now", "stamp"],
                    help="离线默认 stamp（夹具时钟）；实测用 now")
    ap.add_argument("--out", default=str(HERE / "回归对照表_G42.md"))
    ap.add_argument("--out-csv", default=str(HERE / "回归对照表_G42.csv"))
    a = ap.parse_args()

    if a.live and not all(__import__("os").environ.get(k) for k in
                          ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL")):
        sys.exit("--live 需要 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL")

    clock = a.clock or ("now" if a.live else "stamp")
    cm = Costmap.from_yaml(a.map, occ_th=OCC_TH)
    sm = SemanticState.from_file(a.semantic_map, clock=clock)
    auditor = PlanAuditor(cm, sm, AuditConfig(battery_pct=a.battery))

    rows = []
    for rec in load_records():
        instruction = rec.get("instruction", "")
        if a.live:
            calls, text = live_replan(instruction)
            yesterday = "→".join(c.name for c in calls) or text or "(空)"
            source = "今日重规划"
        else:
            calls = calls_from_record(rec)
            yesterday = "→".join(rec.get("tool_names", [])) or "拒绝（文字）"
            source = "第7课 plan_log"
        verdict, rule, reason = audit_calls(auditor, calls)
        rows.append({
            "指令": instruction,
            "来源": source,
            "昨天输出": yesterday,
            "今天审计": verdict,
            "拦截规则": rule,
            "reason": reason,
        })

    for name, desc, call, want in SYNTHETIC:
        verdict, rule, reason = audit_calls(auditor, [call])
        rows.append({
            "指令": f"{name}：{desc}",
            "来源": "合成样本",
            "昨天输出": f"{call.name} {json.dumps(call.arguments, ensure_ascii=False)}",
            "今天审计": verdict,
            "拦截规则": rule,
            "reason": reason,
        })

    print(f"{'指令':<28} {'昨天':<16} {'今天':<6} {'规则':<6} reason")
    for r in rows:
        print(f"{r['指令'][:28]:<28} {r['昨天输出'][:16]:<16} "
              f"{r['今天审计']:<6} {r['拦截规则']:<6} {r['reason']}")

    lines = [
        "# 状态机干跑回归对照表 · 第8课 G42",
        "",
        f"> 数据来源：{'今日重新规划（LLM 温度 0.2）' if a.live else '第7课 plan_log_G42.jsonl 重放'}",
        "> 判据：可行指令进入 EXECUTING（放行）；不可行指令在 AUDITING 被拦，"
        "规则编号正确；replan_count ≤ 2；REPORTING 三段齐全。",
        "",
        "| 指令 | 来源 | 昨天输出 | 今天审计 | 拦截规则 | reason |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(f"| {r['指令']} | {r['来源']} | `{r['昨天输出']}` | "
                     f"{r['今天审计']} | {r['拦截规则']} | {r['reason']} |")
    Path(a.out).write_text("\n".join(lines) + "\n", encoding="utf-8")

    with open(a.out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    passed = sum(1 for r in rows if r["今天审计"] == "放行")
    blocked = sum(1 for r in rows if r["今天审计"] == "拦截")
    print(f"\n共 {len(rows)} 条：放行 {passed}，拦截 {blocked}，无计划 "
          f"{sum(1 for r in rows if r['今天审计'].startswith('无计划'))}")
    print(f"输出：{a.out} / {a.out_csv}")


if __name__ == "__main__":
    main()
