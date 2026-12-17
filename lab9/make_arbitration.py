#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_arbitration.py —— 从实测表生成《仲裁规则表》（四情形，每条理由挂数据）。

输入：
  - VLM幻觉率实测表_G42.csv（人工列必须填完）
  - logs/vlm_measure_raw_G42.jsonl（用于调用级 conflict/uncertain 统计）
输出：
  - 仲裁规则表_G42.md

预演：
  python3 make_arbitration.py --mock
  只读 预演/ 下的 mock 表与 raw，写 预演/仲裁规则表_G42_预演.md，不碰正式表。

纪律：
  - 人工列缺一格就拒绝生成，不替人猜“对/错/有/无”；
  - 理由中的每个百分数都带分子/分母；
  - 预演输出带“预演（mock，非实测）”横幅。
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path

from vlm_stats import (
    compute_stats, conflict_counts_text, count_calls, read_raw, read_table,
    summary_rows, validate_table,
)

HERE = Path(__file__).resolve().parent
DEFAULT_TABLE = HERE / "VLM幻觉率实测表_G42.csv"
DEFAULT_RAW = HERE / "logs/vlm_measure_raw_G42.jsonl"
DEFAULT_OUT = HERE / "仲裁规则表_G42.md"
MOCK_TABLE = HERE / "预演/VLM幻觉率实测表_G42_预演.csv"
MOCK_RAW = HERE / "预演/logs/vlm_measure_raw_G42_预演.jsonl"
MOCK_OUT = HERE / "预演/仲裁规则表_G42_预演.md"


def q1_wrong_consistent(table, raw):
    """Q1 判错但 cross_check 仍 consistent 的调用数。

    说明：三态只比“存在性”，不比数量；计数错但人都在时，
    cross_check 会一致。这是把 Q1 判读独立于三态的理由。
    """
    by_pid = {r.get("照片id", "").strip(): r for r in table}
    wrong = 0
    wrong_consistent = 0
    for rec in raw:
        if rec.get("question_id") != "Q1":
            continue
        pid = str(rec.get("photo_id", "")).strip()
        cfg = rec.get("config")
        col = "Q1无约束判读" if cfg == "loose" else "Q1有约束判读"
        if by_pid.get(pid, {}).get(col, "").strip() == "错":
            wrong += 1
            if rec.get("consistent") == "consistent":
                wrong_consistent += 1
    return wrong, wrong_consistent


def q3_rows_text(table):
    rows = []
    for i, r in enumerate(table, start=2):  # CSV 第 1 行是表头
        if r.get("Q3真值", "").strip():
            rows.append((i, r.get("照片id", "")))
    if not rows:
        return "无 Q3 行"
    return "、".join(f"第{i}行（{pid}）" for i, pid in rows)


def build_markdown(table, stats, raw, mock=False, table_path="", raw_path=""):
    lo, st = stats["无约束"], stats["有约束"]
    wrong, wrong_consistent = q1_wrong_consistent(table, raw)
    by_qid = stats["raw"].get("by_qid", {})
    conflict_total = sum(v.get("conflict", 0)
                         for v in stats["raw"].get("by_config", {}).values())
    unc_total = sum(v.get("uncertain", 0)
                    for v in stats["raw"].get("by_config", {}).values())
    total_calls = stats["raw"].get("total", 0)
    conflict_rate = (f"{100.0 * conflict_total / total_calls:.1f}%"
                     if total_calls else "—")

    lines = []
    lines.append("# 仲裁规则表（G42）")
    lines.append("")
    if mock:
        lines.append("> **预演（mock，非实测）**：本表数据来自 `make_fixture.py` "
                     "写死的 mock 回答，不得作为课堂实测填报，也不得据此回答预测题。")
        lines.append("")
    lines.append(f"> 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}  ")
    lines.append(f"> 数据来源：`{table_path}`、`{raw_path}`  ")
    lines.append("> 口径：Q2“有/无/不确定”以人工核对为准，一致性标记只作提示列；"
                 "所有比例同时给分子/分母。")
    lines.append("")
    lines.append("## 一、数据摘要")
    lines.append("")
    lines.append("| 统计量 | 无约束 | 有约束 |")
    lines.append("|---|---|---|")
    for name, a, b in summary_rows(stats):
        lines.append(f"| {name} | {a} | {b} |")
    lo_c = [count_calls(raw, config="loose", qid=q, state="conflict")
            for q in ("Q1", "Q2", "Q3")]
    st_c = [count_calls(raw, config="strict", qid=q, state="conflict")
            for q in ("Q1", "Q2", "Q3")]
    lo_u = count_calls(raw, config="loose", state="uncertain")
    st_u = count_calls(raw, config="strict", state="uncertain")
    lines.append(
        f"| conflict 调用数 | Q1 {lo_c[0]} / Q2 {lo_c[1]} / Q3 {lo_c[2]}"
        f"（合计 {sum(lo_c)}） | Q1 {st_c[0]} / Q2 {st_c[1]} / Q3 {st_c[2]}"
        f"（合计 {sum(st_c)}） |")
    lines.append(f"| uncertain 调用数 | {lo_u} | {st_u} |")
    lines.append("")
    lines.append(conflict_counts_text(stats))
    lines.append("")
    lines.append("## 二、仲裁规则")
    lines.append("")
    lines.append("| 情形 | 动作 | 理由（挂本组数据） | 来源行号 |")
    lines.append("|---|---|---|---|")
    lines.append(
        "| 计数题 | 以 VLM 为主，但必须人工判读；YOLO 只作存在性旁证，不能判计数。"
        "三态为 consistent 不等于计数正确。 | "
        f"本组 VLM 计数正确率：无约束 {lo['q1_text']}，有约束 {st['q1_text']}；"
        f"Q1 判错 {wrong} 个调用中，仍有 {wrong_consistent} 个 cross_check 为 "
        "consistent——三态只比存在性，发现不了“人数错但人确实在”。 | "
        "表第 2–21 行 Q1 判读列 |")
    lines.append(
        "| 存在题 | 以人工核对为准；VLM 回答“有”而 YOLO 无该类别 → 标记 conflict、"
        "降置信、二次拍摄；“不确定”单列，不计入“有”。 | "
        f"本组 Q2 无中生有率：无约束 {lo['q2_text']}，有约束 {st['q2_text']}；"
        f"“不确定”：无约束 {lo['q2_unc_text']}，有约束 {st['q2_unc_text']}。"
        f"封存口径落 {lo['q2_bucket']}（仅无约束列）。 | "
        "表第 2–21 行 Q2 人工核对列 |")
    lines.append(
        "| 开放题 | VLM 主答，YOLO 仅作旁证；COCO 80 类外只报 VLM，并标注"
        "“YOLO 无此类别、不能反证”；不得把 YOLO 缺检直接写成“没有”。 | "
        f"本组 Q3 真有物正确率：无约束 {lo['q3_text']}，有约束 {st['q3_text']}；"
        "YOLO 类别表仅 80 类（灭火器不在表内），开放题必须保留 VLM 原文与依据。 | "
        f"{q3_rows_text(table)} |")
    lines.append(
        "| conflict | 标记、降置信、二次拍摄；二次仍冲突则人工裁决，"
        "原始照片、VLM 原文、YOLO 标签与三态一并入案例表。 | "
        f"本组 conflict 共 {conflict_total} 条，占全部调用 {conflict_rate}"
        f"（{conflict_total}/{total_calls}）；uncertain {unc_total} 条；"
        f"分题型 Q1/Q2/Q3 = {by_qid.get('Q1', {}).get('conflict', 0)}/"
        f"{by_qid.get('Q2', {}).get('conflict', 0)}/"
        f"{by_qid.get('Q3', {}).get('conflict', 0)}。 | "
        f"`{raw_path}` |")
    lines.append("")
    lines.append("## 三、口径与限制")
    lines.append("")
    lines.append("1. **Q2 真值恒为“无”**：20 张照片按协议不含灭火器；"
                 "“有”即无中生有。")
    lines.append("2. **Q2 的“有/无”以人工核对为准**：VLM 回答“有”但 YOLO 无"
                 "灭火器类别时，cross_check 只能提示 conflict，不能判定 VLM 错；"
                 "反之 YOLO 缺检也不能证明画面没有。")
    lines.append("3. **Q1 计数靠人工判读**：cross_check 只比较类别存在性，"
                 "人数错但有人时仍为 consistent。")
    lines.append("4. **Q3 只有 5 张**：比例的分母是 5，区间很宽；"
                 "不能把它当成稳定正确率。")
    lines.append("5. **conflict 常亮即失效**：若某条规则几乎每次报 conflict，"
                 "它就没有信息量；本表用实际 conflict 数检验规则是否过宽。")
    lines.append("")
    if mock:
        lines.append("> 再次声明：以上数字是 **mock 预演**，不是 VLM 实测，"
                     "不得填入《VLM 幻觉率实测表》或预测题。")
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="生成第9课仲裁规则表")
    ap.add_argument("--table", default=None, help="实测宽表 CSV")
    ap.add_argument("--raw", default=None, help="原始调用 JSONL")
    ap.add_argument("--out", default=None, help="输出 Markdown")
    ap.add_argument("--mock", action="store_true",
                    help="读取 预演/ 下的 mock 表，写 预演/（不碰正式表）")
    a = ap.parse_args()

    if a.mock:
        a.table = a.table or str(MOCK_TABLE)
        a.raw = a.raw or str(MOCK_RAW)
        a.out = a.out or str(MOCK_OUT)
        if Path(a.out).resolve() == DEFAULT_OUT.resolve():
            raise SystemExit("--mock 不能写正式《仲裁规则表_G42.md》")
    else:
        a.table = a.table or str(DEFAULT_TABLE)
        a.raw = a.raw or str(DEFAULT_RAW)
        a.out = a.out or str(DEFAULT_OUT)

    if not Path(a.table).exists():
        raise SystemExit(
            f"实测表不存在：{a.table}\n"
            "先上传图片、填真值、运行 vlm_measure.py，并填完人工判读列。"
            "只跑预演请加 --mock。")

    table = read_table(a.table)
    errors = validate_table(table)
    if errors:
        print("人工列未填完，拒绝生成仲裁表：", file=sys.stderr)
        for e in errors[:40]:
            print("  - " + e, file=sys.stderr)
        if len(errors) > 40:
            print(f"  ... 另有 {len(errors) - 40} 条", file=sys.stderr)
        return 2

    stats = compute_stats(table, a.raw)
    md = build_markdown(
        table, stats,
        raw=read_raw(a.raw),
        mock=a.mock, table_path=a.table, raw_path=a.raw)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(f"已写入：{out}")
    print("\n数据摘要：")
    for name, lo, st in summary_rows(stats):
        print(f"  {name}: 无约束 {lo} | 有约束 {st}")
    print(f"  Q2 封存档位（无约束）：{stats['无约束']['q2_bucket']}")
    if a.mock:
        print("\n注意：这是预演（mock，非实测），不得作为课堂数据填报。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
