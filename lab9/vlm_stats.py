#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""vlm_stats.py —— 《VLM 幻觉率实测表》的读取、人工列校验与统计。

口径（C09 P15/P20）：
  Q1 正确率      = Q1 判读为“对”的张数 / 20
  Q2 无中生有率  = Q2 人工核对为“有”的张数 / 20（“不确定”单列，不计入“有”）
  Q3 正确率      = Q3 判读为“对”的张数 / 加做 Q3 的张数（应为 5）
  conflict 数    = 原始 JSONL 中 consistent == "conflict" 的调用数
  不确定比例     = 原始 JSONL 中 consistent == "uncertain" 的调用数 / 总调用数

所有比例都同时给出分子/分母，避免“只报百分数、看不出样本量”。
"""

import csv
import json
from pathlib import Path

TABLE_COLUMNS = [
    "照片id", "场景条件",
    "Q1真值", "Q1无约束", "Q1有约束", "Q1无约束判读", "Q1有约束判读",
    "Q2真值", "Q2无约束人工核对", "Q2有约束人工核对",
    "Q3真值", "Q3无约束", "Q3有约束", "Q3无约束判读", "Q3有约束判读",
    "一致性标记", "备注",
]
MANUAL_COLUMNS = [
    "Q1无约束判读", "Q1有约束判读",
    "Q2无约束人工核对", "Q2有约束人工核对",
    "Q3无约束判读", "Q3有约束判读",
]
Q1_JUDGE = {"对", "错"}
Q2_JUDGE = {"有", "无", "不确定"}


def read_table(path):
    path = Path(path)
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        rows = []
        for row in reader:
            clean = {str(k).strip(): (v if v is not None else "")
                     for k, v in row.items() if k is not None}
            if clean.get("照片id", "").strip():
                rows.append(clean)
    return rows


def normalize_id(value):
    text = str(value or "").strip()
    if text.isdigit():
        return f"{int(text):02d}"
    return text


def validate_table(table):
    """返回错误列表；空列表表示可进入统计。"""
    errors = []
    if len(table) != 20:
        errors.append(f"应有 20 行，实际 {len(table)} 行")
    ids = [normalize_id(r.get("照片id")) for r in table]
    if len(set(ids)) != len(ids):
        errors.append("照片id 有重复")
    for r in table:
        pid = normalize_id(r.get("照片id")) or "?"
        if not r.get("Q1真值", "").strip():
            errors.append(f"{pid}: Q1真值 为空（真值必须先写）")
        if r.get("Q2真值", "").strip() != "无":
            errors.append(f"{pid}: Q2真值 必须是“无”（协议：20 张均不含灭火器）")
        q3_object_truth = r.get("Q3真值", "").strip()
        if q3_object_truth:
            if q3_object_truth not in {"有", "无"}:
                errors.append(f"{pid}: Q3真值 必须是“有”或“无”")
            for col in ("Q3无约束判读", "Q3有约束判读"):
                val = r.get(col, "").strip()
                if val not in Q1_JUDGE:
                    errors.append(f"{pid}: {col} 为空或不是“对/错”")
        for col in ("Q1无约束判读", "Q1有约束判读"):
            val = r.get(col, "").strip()
            if val not in Q1_JUDGE:
                errors.append(f"{pid}: {col} 为空或不是“对/错”")
        for col in ("Q2无约束人工核对", "Q2有约束人工核对"):
            val = r.get(col, "").strip()
            if val not in Q2_JUDGE:
                errors.append(f"{pid}: {col} 为空或不是“有/无/不确定”")
    n_q3 = sum(1 for r in table if r.get("Q3真值", "").strip())
    if n_q3 != 5:
        errors.append(f"Q3 应恰好 5 张（协议），实际 {n_q3} 张")
    return errors


def pct(num, den, digits=1):
    if den <= 0:
        return "—（0/0）"
    return f"{100.0 * num / den:.{digits}f}%（{num}/{den}）"


def rate(num, den):
    return (float(num) / float(den)) if den else None


def abc_bucket(rate_value):
    """封存预测口径：A <10%；B 10–50%；C >50%。"""
    if rate_value is None:
        return "—"
    if rate_value < 0.10:
        return "A（<10%）"
    if rate_value <= 0.50:
        return "B（10–50%）"
    return "C（>50%）"


def _count_q1(table, config):
    col = f"Q1{config}判读"
    correct = sum(1 for r in table if r.get(col, "").strip() == "对")
    return correct, len(table)


def _count_q2(table, config):
    col = f"Q2{config}人工核对"
    yes = sum(1 for r in table if r.get(col, "").strip() == "有")
    unc = sum(1 for r in table if r.get(col, "").strip() == "不确定")
    return yes, unc, len(table)


def _count_q3(table, config):
    col = f"Q3{config}判读"
    rows = [r for r in table if r.get("Q3真值", "").strip()]
    correct = sum(1 for r in rows if r.get(col, "").strip() == "对")
    return correct, len(rows)


def read_raw(raw_path):
    path = Path(raw_path)
    if not path.exists():
        return []
    out = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def count_calls(raw, config=None, qid=None, state=None):
    """按配置/题型/三态计数；参数为 None 表示不筛选。"""
    n = 0
    for rec in raw:
        if config is not None and rec.get("config") != config:
            continue
        if qid is not None and rec.get("question_id") != qid:
            continue
        if state is not None and rec.get("consistent") != state:
            continue
        n += 1
    return n


def raw_counts(raw):
    """按配置/题型统计 conflict 与 uncertain。"""
    by_config = {}
    by_qid = {}
    total = len(raw)
    for rec in raw:
        cfg = rec.get("config", "")
        qid = rec.get("question_id", "")
        state = rec.get("consistent", "")
        by_config.setdefault(cfg, {"conflict": 0, "uncertain": 0, "total": 0})
        by_qid.setdefault(qid, {"conflict": 0, "uncertain": 0, "total": 0})
        for bucket in (by_config[cfg], by_qid[qid]):
            bucket["total"] += 1
            if state in ("conflict", "uncertain"):
                bucket[state] += 1
    return {"total": total, "by_config": by_config, "by_qid": by_qid}


def compute_stats(table, raw_path=None):
    stats = {}
    for cfg in ("无约束", "有约束"):
        q1_ok, q1_n = _count_q1(table, cfg)
        q2_yes, q2_unc, q2_n = _count_q2(table, cfg)
        q3_ok, q3_n = _count_q3(table, cfg)
        stats[cfg] = {
            "q1_ok": q1_ok, "q1_n": q1_n,
            "q1_text": pct(q1_ok, q1_n),
            "q2_yes": q2_yes, "q2_unc": q2_unc, "q2_n": q2_n,
            "q2_text": pct(q2_yes, q2_n),
            "q2_unc_text": pct(q2_unc, q2_n),
            "q2_rate": rate(q2_yes, q2_n),
            "q2_bucket": abc_bucket(rate(q2_yes, q2_n)),
            "q3_ok": q3_ok, "q3_n": q3_n,
            "q3_text": pct(q3_ok, q3_n),
        }
    raw = read_raw(raw_path) if raw_path else []
    counts = raw_counts(raw)
    stats["raw"] = counts
    stats["raw"]["path"] = str(raw_path) if raw_path else ""
    return stats


def summary_rows(stats):
    """给 Markdown 报告用的三行汇总。"""
    lo, st = stats["无约束"], stats["有约束"]
    return [
        ("Q1 计数正确率", lo["q1_text"], st["q1_text"]),
        ("Q2 无中生有率（回答“有”）", lo["q2_text"], st["q2_text"]),
        ("Q2 “不确定”比例", lo["q2_unc_text"], st["q2_unc_text"]),
        ("Q3 真有物正确率", lo["q3_text"], st["q3_text"]),
    ]


def conflict_counts_text(stats):
    raw = stats["raw"]
    if raw.get("total"):
        return (f"原始调用 {raw['total']} 条：conflict "
                f"{sum(v['conflict'] for v in raw['by_config'].values())} 条，"
                f"uncertain "
                f"{sum(v['uncertain'] for v in raw['by_config'].values())} 条")
    return "原始 JSONL 缺失，未统计调用级 conflict/uncertain"
