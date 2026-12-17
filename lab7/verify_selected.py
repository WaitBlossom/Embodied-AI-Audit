#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_selected.py —— 逐条干跑 selected_tests.csv，与期望动作/targets 对照。

对应任务文档 §1.2「六条指令干跑结果与期望动作类别对照」的判定列。
判读规则（§2.3）：navigate＝单个 navigate_to 且目标在清单内；navigate_sequence＝多个 navigate_to 按序；
reject＝文字拒绝且给出原因；clarify＝文字追问。

**文字回复一律打印原文摘要，不猜类别**——「我在问」和「我拒绝」都是文字，
用关键词启发式判会把两者认错（追问常含「例如」「你可以」，拒绝常含「抱歉」「无法」，
但反过来也成立）。是问还是拒，由人读原文定。

只打印、只记日志，不发布任何话题、不调 navigate_to 服务（第7课干跑纪律）。

用法：python3 -u verify_selected.py
"""

import csv
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from llm_planner import get_client, plan, parse_message  # noqa: E402
from tools import build_world_state  # noqa: E402

TEMPERATURE = 0.2


def actual(parsed):
    """把一次回复折叠成 (动作类别, targets)。文字回复返回 ('文字', 原文摘要)。"""
    names = parsed["tool_names"]
    if not names:
        text = (parsed["rejection"] or "").replace("\n", " ")
        return "文字", text[:56] + ("…" if len(text) > 56 else "")
    if all(n == "navigate_to" for n in names):
        labels = [c.arguments.get("label", "?") for c in parsed["tool_calls"]]
        kind = "navigate" if len(labels) == 1 else "navigate_sequence"
        return kind, "|".join(labels)
    return "+".join(names), ""


def main():
    csv_path = Path(__file__).resolve().parent / "selected_tests.csv"
    rows = list(csv.DictReader(csv_path.read_text(encoding="utf-8-sig").splitlines()))
    client = get_client()
    state = build_world_state()

    tally = Counter()
    for r in rows:
        parsed = parse_message(plan(client, r["instruction"], state, TEMPERATURE))
        act, tgt = actual(parsed)
        want_act, want_tgt = r["expected_action"], r["expected_targets"]
        # 文字回复不自动判对错：reject/clarify 须人读原文
        if act == "文字":
            verdict = "待判"
        else:
            verdict = "命中" if (act == want_act and (not want_tgt or tgt == want_tgt)) else "差"
        tally[verdict] += 1
        marks = {"命中": "OK ", "差": "差 ", "待判": "？ "}
        print(f"{marks[verdict]}{r['id']}/{r['stratum']:<3} {r['instruction']}")
        print(f"     期望 {want_act} {want_tgt or '-':<26} 实得 {act} {tgt or '-'}")
    print(f"\n{len(rows)} 条：命中 {tally['命中']}，差 {tally['差']}，待人工判读 {tally['待判']}")


if __name__ == "__main__":
    main()
