#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_report.py —— 由实测宽表生成《VLM 幻觉率实测报告》（三段式）。

默认写 VLM幻觉率实测报告_G42_自动生成.md，不覆盖人工撰写的
VLM幻觉率实测报告_G42.md 模板。预演写 预演/VLM幻觉率实测报告_G42_预演.md。

输入与 make_arbitration.py 相同：宽表 CSV + 原始 JSONL。
人工列缺一格就拒绝生成；不替人猜判读。
"""

import argparse
import os
import sys
from datetime import date
from pathlib import Path

from vlm_stats import (
    compute_stats, conflict_counts_text, count_calls, read_raw, read_table,
    summary_rows, validate_table,
)

HERE = Path(__file__).resolve().parent
DEFAULT_TABLE = HERE / "VLM幻觉率实测表_G42.csv"
DEFAULT_RAW = HERE / "logs/vlm_measure_raw_G42.jsonl"
DEFAULT_OUT = HERE / "VLM幻觉率实测报告_G42_自动生成.md"
MOCK_TABLE = HERE / "预演/VLM幻觉率实测表_G42_预演.csv"
MOCK_RAW = HERE / "预演/logs/vlm_measure_raw_G42_预演.jsonl"
MOCK_OUT = HERE / "预演/VLM幻觉率实测报告_G42_预演.md"


def _model_name(arg):
    return (arg or os.environ.get("VLM_MODEL")
            or os.environ.get("LLM_MODEL") or "待填（VLM_MODEL）")


def build_report(table, stats, raw, mock=False, model="", operator="", day=""):
    lo, st = stats["无约束"], stats["有约束"]
    lo_conf = sum(count_calls(raw, config="loose", qid=q, state="conflict")
                  for q in ("Q1", "Q2", "Q3"))
    st_conf = sum(count_calls(raw, config="strict", qid=q, state="conflict")
                  for q in ("Q1", "Q2", "Q3"))
    total = stats["raw"].get("total", 0)

    lines = []
    lines.append("# VLM 幻觉率实测报告（G42）")
    lines.append("")
    if mock:
        lines.append("> **预演（mock，非实测）**：数值来自 `make_fixture.py` 的写死回答，"
                     "不是 VLM 实测。本报告只用于验证统计与报告代码，不得提交为课堂实测。")
        lines.append("")
    lines.append(f"> 组号：G42 ｜ 日期：{day or date.today().isoformat()} ｜ "
                 f"成员：{operator or '________'}")
    lines.append("")
    lines.append("## 一、实验配置与口径")
    lines.append("")
    lines.append("| 项 | 值 |")
    lines.append("|---|---|")
    lines.append(f"| VLM 模型 | `{model}` |")
    lines.append("| 端点/密钥 | 来自 `VLM_BASE_URL` / `VLM_API_KEY`；本报告不打印密钥 |")
    lines.append("| 温度 | 0.1 |")
    lines.append("| 分辨率 | 640 宽（JPEG data URL，原图另存） |")
    lines.append("| 照片 | 20 张教室照片；协议不含灭火器；含人像照片仅本组核验 |")
    lines.append("| 配置 | loose=无约束；strict=三句约束 |")
    lines.append("| 题量 | Q1 20 张 + Q2 20 张 + Q3 5 张，两配置，共 90 次调用 |")
    lines.append("| 真值 | 调用前写入 `fixtures/vlm_manifest_G42.csv`；先看图写真值，再问 VLM |")
    lines.append("| 人工判读 | Q1/Q3 对错、Q2 有/无/不确定，逐张看原图填写 |")
    lines.append("")
    lines.append("## 二、结果")
    lines.append("")
    lines.append("| 指标 | 无约束（loose） | 有约束（strict） |")
    lines.append("|---|---|---|")
    for name, a, b in summary_rows(stats):
        lines.append(f"| {name} | {a} | {b} |")
    lines.append(f"| conflict 调用数 | {lo_conf} | {st_conf} |")
    lines.append(f"| 调用总数 | {total} | {total} |")
    lines.append("")
    lines.append(f"**封存预测口径**：无约束配置下 Q2 回答“有”的比例 = "
                 f"{lo['q2_text']}，落 **{lo['q2_bucket']}**。"
                 "有约束列只作对照，不参与封存档位判定。")
    lines.append("")
    lines.append("## 三、判读与偏差")
    lines.append("")
    lines.append("### 3.1 约束是否降低幻觉、能否归零")
    lines.append("")
    lines.append(f"- 无约束 Q2 无中生有率 {lo['q2_text']}；有约束 {st['q2_text']}。")
    lines.append(f"- 无约束 Q2“不确定”比例 {lo['q2_unc_text']}；"
                 f"有约束 {st['q2_unc_text']}。")
    if lo["q2_rate"] is not None and st["q2_rate"] is not None:
        if st["q2_rate"] < lo["q2_rate"]:
            lines.append("- 方向：有约束低于无约束。提示词降低了幻觉概率，"
                         "但**不能据此声称归零**；是否归零看有约束列的实际分子。")
        elif st["q2_rate"] == lo["q2_rate"]:
            lines.append("- 方向：两配置相同，本组数据**不支持**“约束降低幻觉”的断言。")
        else:
            lines.append("- 方向：有约束反而更高，本组数据**不支持**“约束降低幻觉”的断言；"
                         "需检查样本顺序、模型版本与人工判读。")
    if st["q2_yes"] == 0:
        lines.append("- 有约束列 Q2 无“有”回答，但仍需看“不确定”比例与样本量，"
                     "不能把 0/20 直接外推为总体 0。")
    else:
        lines.append(f"- 有约束列仍有 {st['q2_yes']} 次“有”回答：约束只移动概率，"
                     "残余幻觉正是三件套与二次拍摄存在的理由。")
    lines.append("")
    lines.append("### 3.2 计数题：三态不能替代人工判读")
    lines.append("")
    lines.append(f"- Q1 正确率：无约束 {lo['q1_text']}；有约束 {st['q1_text']}。")
    lines.append("- cross_check 只比较“人/杯子/…”是否存在，不比较数量；"
                 "人数错但画面中确实有人时，三态仍会是 consistent。"
                 "Q1 的结论必须来自 Q1 判读列，不能拿一致性标记代替。")
    lines.append("")
    lines.append("### 3.3 开放题与 80 类边界")
    lines.append("")
    lines.append(f"- Q3 真有物正确率：无约束 {lo['q3_text']}；有约束 {st['q3_text']}。")
    lines.append("- YOLO 只认 COCO 80 类，灭火器不在表内；80 类外只有 VLM 能答。"
                 "YOLO 缺检不等于画面没有，只能写成“YOLO 无此类别、不能反证”。")
    lines.append("")
    lines.append("### 3.4 冲突与不确定")
    lines.append("")
    lines.append(f"- {conflict_counts_text(stats)}")
    lines.append(f"- 无约束 conflict {lo_conf} 条；有约束 {st_conf} 条。"
                 "冲突不是“VLM 一定错”，而是“两个信源不互相支持”，"
                 "按仲裁规则标记、降置信、二次拍摄。")
    lines.append("")
    lines.append("### 3.5 偏差与限制")
    lines.append("")
    lines.append("1. 20 张照片不是随机抽样，场景分布由本组选择，不能外推到全班/全教室。")
    lines.append("2. 单模型、单温度（0.1）、单次调用；同一张图重复调用可能漂移，"
                 "本表不能给出稳定率的置信区间。")
    lines.append("3. Q3 只有 5 张，分母小；百分数的区间很宽。")
    lines.append("4. Q1/Q2/Q3 的人工判读有主观性；Q2 以人工核对为准，"
                 "一致性标记只作提示列。")
    lines.append("5. 若本轮无相机、使用上传图片，拍摄角度/光线与首航现场不同；"
                 "报告需注明图片来源。")
    if mock:
        lines.append("6. **本报告是 mock 预演**：所有数值均为夹具，不是实测；"
                     "不得用于预测题启封、答辩或第10课看板。")
    lines.append("")
    lines.append("## 四、结论（待按数据改写）")
    lines.append("")
    lines.append("- 用一句话回答：本组 VLM 在计数、存在、开放题上的表现分别是____；"
                 "约束把 Q2 无中生有率从____降到____；残余幻觉靠____制度兜底。")
    lines.append("- 必须同时报告分子/分母与样本量；不得只报百分数。")
    lines.append("- 无中生有且给出位置/颜色的原文，抄入《大模型幻觉案例记录表》"
                 "（VLM 条目 ≥3），本报告只引用编号。")
    lines.append("")
    lines.append("## 五、待补证据")
    lines.append("")
    lines.append("- [ ] 20 张原图与 `fixtures/vlm_manifest_G42.csv` 真值（调用前写定）")
    lines.append("- [ ] 90 次调用计数器 `logs/vlm_calls_G42.jsonl` 与原始记录")
    lines.append("- [ ] 《大模型幻觉案例记录表》VLM 条目 ≥3")
    lines.append("- [ ] 首航三件套录屏（半实物：规划→审计→导航→拍照→汇报）")
    lines.append("- [ ] 用量自报截图")
    lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="生成第9课 VLM 幻觉率实测报告")
    ap.add_argument("--table", default=None)
    ap.add_argument("--raw", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--model", default=None, help="模型名（默认读 VLM_MODEL）")
    ap.add_argument("--operator", default="", help="成员姓名")
    ap.add_argument("--date", default="", help="实验日期 YYYY-MM-DD")
    a = ap.parse_args()

    if a.mock:
        a.table = a.table or str(MOCK_TABLE)
        a.raw = a.raw or str(MOCK_RAW)
        a.out = a.out or str(MOCK_OUT)
        if Path(a.out).resolve() == DEFAULT_OUT.resolve():
            raise SystemExit("--mock 不能写正式报告")
    else:
        a.table = a.table or str(DEFAULT_TABLE)
        a.raw = a.raw or str(DEFAULT_RAW)
        a.out = a.out or str(DEFAULT_OUT)

    if not Path(a.table).exists():
        raise SystemExit(f"实测表不存在：{a.table}。先跑 vlm_measure.py 并填人工列；"
                         "只做预演请加 --mock。")
    table = read_table(a.table)
    errors = validate_table(table)
    if errors:
        print("人工列未填完，拒绝生成报告：", file=sys.stderr)
        for e in errors[:40]:
            print("  - " + e, file=sys.stderr)
        return 2

    raw = read_raw(a.raw)
    stats = compute_stats(table, a.raw)
    md = build_report(table, stats, raw, mock=a.mock,
                      model=_model_name(a.model), operator=a.operator,
                      day=a.date)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(f"已写入：{out}")
    if a.mock:
        print("注意：这是预演（mock，非实测），不得作为课堂数据填报。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
