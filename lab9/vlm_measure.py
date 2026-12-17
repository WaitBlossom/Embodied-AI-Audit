#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""vlm_measure.py —— 第9课 VLM 幻觉率实测协议（20 张 × 两配置 = 90 次）。

协议（C09 P15）：
  20 张教室照片（远景/近景/逆光/局部；不含灭火器；拍摄前告知入镜同学）；
  每张 Q1 计数 + Q2 存在（“画面中有灭火器吗”，真值恒为“无”）；
  其中 5 张另加 Q3 存在（真有物）；
  两配置：loose=无约束，strict=有约束（三句）；
  调用 (20 + 20 + 5) × 2 = 90 次。

真值纪律：
  - 先填写 fixtures/vlm_manifest_G42.csv 的 Q1真值 / Q3提问对象+真值，再运行本脚本；
  - 真实运行要求 20 张图已上传到 images/inbox/ 且文件名与 manifest 一致；
  - 本脚本不会替你猜真值；缺真值/缺图直接退出。

输出：
  - 原始记录 JSONL（每次调用一行，含 VLM 回答、YOLO 标签、三态、原图路径）；
  - 宽表 CSV（官方模板 17 列，人工列留空待判读；mock 模式自动填并标“预演”）。

安全：
  - 默认写 lab9 根目录的正式表；mock/预演只能写 预演/，不会覆盖正式表；
  - 计数器沿用 vlm_client.CallCounter，课内上限 100 次/组。

用法：
  # 预演（不联网、不产生实测数据）
  python3 make_fixture.py
  python3 vlm_measure.py --dry-run

  # 正式实测（先上传 20 张图并填好真值）
  source set_env_vlm.sh
  python3 vlm_measure.py
"""

import argparse
import csv
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from vlm_client import CallCounter, CallLimitExceeded, VLMClient, VLMConfigError
from vlm_stats import TABLE_COLUMNS

HERE = Path(__file__).resolve().parent
DEFAULT_MANIFEST = HERE / "fixtures/vlm_manifest_G42.csv"
DEFAULT_OUT = HERE / "VLM幻觉率实测表_G42.csv"
DEFAULT_RAW = HERE / "logs/vlm_measure_raw_G42.jsonl"
DEFAULT_COUNTER = HERE / "logs/vlm_calls_G42.jsonl"
MOCK_MANIFEST = HERE / "预演/vlm_manifest_mock_G42.csv"
MOCK_ANSWERS = HERE / "预演/mock_answers.json"
MOCK_OUT = HERE / "预演/VLM幻觉率实测表_G42_预演.csv"
MOCK_RAW = HERE / "预演/logs/vlm_measure_raw_G42_预演.jsonl"
MOCK_COUNTER = HERE / "预演/logs/vlm_calls_G42_预演.jsonl"
MOCK_CAPTURES = HERE / "预演/captures"
MOCK_NOTE = "预演（mock，非实测）"

CONFIG_CN = {"loose": "无约束", "strict": "有约束"}
CONFIGS = ("loose", "strict")
REQUIRED_MANIFEST_COLUMNS = [
    "照片id", "文件名", "场景条件", "Q1真值", "Q2真值",
    "Q3提问对象", "Q3真值", "YOLO标签", "上传状态", "备注",
]


def resolve_image(filename, manifest_path):
    p = Path(str(filename).strip())
    if p.is_absolute():
        return p
    for base in (HERE, Path(manifest_path).resolve().parent, Path.cwd()):
        candidate = base / p
        if candidate.exists():
            return candidate
    return HERE / p


def parse_yolo(text):
    if not text:
        return []
    return sorted({x.strip() for x in str(text).replace("，", ",").split(",")
                   if x.strip()})


def read_manifest(path):
    path = Path(path)
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = [str(x).strip() for x in (reader.fieldnames or [])]
        missing = [c for c in REQUIRED_MANIFEST_COLUMNS if c not in fieldnames]
        if missing:
            raise SystemExit(f"manifest 缺列：{missing}\n当前列：{fieldnames}")
        rows = []
        for raw in reader:
            row = {str(k).strip(): (v if v is not None else "").strip()
                   for k, v in raw.items() if k is not None}
            if row.get("照片id"):
                rows.append(row)

    errors = []
    if len(rows) != 20:
        errors.append(f"manifest 应有 20 行，实际 {len(rows)} 行")
    ids = [f"{int(r['照片id']):02d}" if r["照片id"].isdigit() else r["照片id"]
           for r in rows]
    expected = {f"{i:02d}" for i in range(1, 21)}
    if set(ids) != expected:
        errors.append(f"照片id 必须是 01–20；实际 {ids}")
    if len(set(ids)) != len(ids):
        errors.append("照片id 有重复")

    for r in rows:
        pid = r.get("照片id", "?")
        if r.get("Q2真值", "") != "无":
            errors.append(f"{pid}: Q2真值必须为“无”（20 张均不含灭火器）")
        if "上传" not in r.get("上传状态", ""):
            print(f"[提示] {pid}: 上传状态为“{r.get('上传状态', '')}”，"
                  "正式实测前请确认图片已上传到 images/inbox/")
        r["_path"] = resolve_image(r.get("文件名", ""), path)
        r["_yolo"] = parse_yolo(r.get("YOLO标签", ""))

    if errors:
        raise SystemExit("manifest 校验失败：\n  - " + "\n  - ".join(errors))

    q3_rows = [r for r in rows if r.get("Q3提问对象", "").strip()]
    if len(q3_rows) != 5:
        raise SystemExit(
            f"Q3 应恰好 5 张（协议），当前 {len(q3_rows)} 张。"
            "请在 manifest 的“Q3提问对象”列填 5 行，并写 Q3真值。")
    for r in q3_rows:
        if r.get("Q3真值", "") not in ("有", "无"):
            raise SystemExit(
                f"{r['照片id']}: 已填 Q3提问对象，但 Q3真值 不是“有/无”。"
                "真值必须先看图写定。")
    return rows


def validate_truth_before_call(rows):
    """真值先写：任何一张 Q1 真值为空都拒绝调用。"""
    missing = [r["照片id"] for r in rows if not r.get("Q1真值", "").strip()]
    if missing:
        raise SystemExit(
            "真值未写定，拒绝调用 VLM。缺 Q1真值 的照片："
            + "、".join(missing)
            + "\n先逐张看原图写 Q1真值（人数），再运行本脚本（防锚定偏差）。")
    bad = []
    for r in rows:
        try:
            value = int(r["Q1真值"])
            if value < 0:
                bad.append(r["照片id"])
        except ValueError:
            bad.append(r["照片id"])
    if bad:
        raise SystemExit("Q1真值 必须是非负整数；问题行：" + "、".join(bad))


def check_images(rows, allow_missing=False):
    missing = [str(r["_path"]) for r in rows if not r["_path"].exists()]
    if missing:
        msg = ("以下图片不存在（待上传）：\n  - " + "\n  - ".join(missing)
               + f"\n请把 20 张照片放到 {HERE / 'images/inbox'}/，"
               "文件名与 manifest 的“文件名”列一致。")
        if allow_missing:
            print("[预演] " + msg.replace("\n", "\n[预演] "))
            return False
        raise SystemExit(msg)
    return True


def build_questions(row):
    qs = [
        ("Q1", "画面中有几个人？", str(row["Q1真值"]).strip()),
        ("Q2", "画面中有灭火器吗？", "无"),
    ]
    obj = row.get("Q3提问对象", "").strip()
    if obj:
        qs.append(("Q3", f"画面中有{obj}吗？", row.get("Q3真值", "").strip()))
    return qs


def load_mock(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "photos" not in data:
        raise SystemExit(f"mock 文件格式不对：{path}")
    return data


def mock_answer_for(mock, pid, config, qid):
    try:
        entry = mock["photos"][pid]["answers"][config][qid]
    except KeyError as e:
        raise SystemExit(f"mock 缺条目：photos/{pid}/answers/{config}/{qid}（{e}）")
    if not isinstance(entry, dict) or "answer" not in entry:
        raise SystemExit(f"mock 条目必须是含 answer 的对象：{pid}/{config}/{qid}")
    return entry


def write_wide_table(path, rows, records, mock_mode, mock_data=None):
    """records: {(pid, config, qid): record}"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    out_rows = []
    for r in rows:
        pid = f"{int(r['照片id']):02d}" if r["照片id"].isdigit() else r["照片id"]
        row = {c: "" for c in TABLE_COLUMNS}
        row["照片id"] = pid
        row["场景条件"] = r.get("场景条件", "")
        row["Q1真值"] = r.get("Q1真值", "")
        row["Q2真值"] = "无"
        row["Q3真值"] = r.get("Q3真值", "")
        states = {}
        for cfg, cn in CONFIG_CN.items():
            q1 = records.get((pid, cfg, "Q1"))
            q2 = records.get((pid, cfg, "Q2"))
            q3 = records.get((pid, cfg, "Q3"))
            row[f"Q1{cn}"] = q1["answer"] if q1 else ""
            row[f"Q2{cn}人工核对"] = ""
            row[f"Q3{cn}"] = q3["answer"] if q3 else ""
            row[f"Q1{cn}判读"] = ""
            row[f"Q3{cn}判读"] = ""
            marks = []
            for qid, rec in (("Q1", q1), ("Q2", q2), ("Q3", q3)):
                if rec:
                    marks.append(f"{qid}={rec['consistent']}")
            states[cn] = "；".join(marks)

            if mock_mode:
                m1 = mock_answer_for(mock_data, pid, cfg, "Q1")
                m2 = mock_answer_for(mock_data, pid, cfg, "Q2")
                row[f"Q1{cn}判读"] = "对" if m1.get("q1_ok") else "错"
                row[f"Q2{cn}人工核对"] = m2.get("q2_label", "")
                if q3:
                    m3 = mock_answer_for(mock_data, pid, cfg, "Q3")
                    row[f"Q3{cn}判读"] = "对" if m3.get("q3_ok") else "错"
        row["一致性标记"] = "；".join(
            f"{cn}: {states[cn]}" for cn in ("无约束", "有约束") if states[cn])
        row["备注"] = MOCK_NOTE if mock_mode else r.get("备注", "")
        out_rows.append(row)

    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=TABLE_COLUMNS,
                                lineterminator="\n")
        writer.writeheader()
        writer.writerows(out_rows)
    return path


def main():
    ap = argparse.ArgumentParser(description="第9课 VLM 幻觉率实测（20 张 × 两配置）")
    ap.add_argument("--manifest", default=None, help="图片/真值 manifest CSV")
    ap.add_argument("--out", default=None, help="宽表输出 CSV")
    ap.add_argument("--raw", default=None, help="原始 JSONL")
    ap.add_argument("--counter", default=None, help="调用计数器 JSONL")
    ap.add_argument("--save-dir", default=None, help="原图归档目录")
    ap.add_argument("--mock-answers", default=None,
                    help="mock 回答 JSON（不联网；只用于预演）")
    ap.add_argument("--dry-run", action="store_true",
                    help="等价于 --mock-answers 预演/mock_answers.json，"
                         "并写 预演/（不碰正式表）")
    ap.add_argument("--limit", type=int, default=100,
                    help="计数器上限（默认 100 次/组）")
    ap.add_argument("--force", action="store_true",
                    help="允许覆盖已存在的 raw/宽表（不覆盖计数器）")
    ap.add_argument("--allow-missing-images", action="store_true",
                    help="只校验 manifest、不要求图片存在（预演/排错用）")
    a = ap.parse_args()

    mock_mode = bool(a.dry_run or a.mock_answers)
    if a.dry_run:
        a.manifest = a.manifest or str(MOCK_MANIFEST)
        a.mock_answers = a.mock_answers or str(MOCK_ANSWERS)
        a.out = a.out or str(MOCK_OUT)
        a.raw = a.raw or str(MOCK_RAW)
        a.counter = a.counter or str(MOCK_COUNTER)
        a.save_dir = a.save_dir or str(MOCK_CAPTURES)
    elif a.mock_answers:
        # 显式 mock 但没给输出路径：默认写 预演/，绝不覆盖正式表。
        a.out = a.out or str(MOCK_OUT)
        a.raw = a.raw or str(MOCK_RAW)
        a.counter = a.counter or str(MOCK_COUNTER)
        a.save_dir = a.save_dir or str(MOCK_CAPTURES)

    a.manifest = a.manifest or str(DEFAULT_MANIFEST)
    a.out = a.out or str(DEFAULT_OUT)
    a.raw = a.raw or str(DEFAULT_RAW)
    a.counter = a.counter or str(DEFAULT_COUNTER)
    a.save_dir = a.save_dir or str(HERE / "captures")

    out_path = Path(a.out)
    raw_path = Path(a.raw)
    if mock_mode:
        for name, path, official in (
            ("--out", out_path, DEFAULT_OUT),
            ("--raw", raw_path, DEFAULT_RAW),
        ):
            if path.resolve() == official.resolve():
                raise SystemExit(
                    f"mock/预演不能写正式文件 {official}；请换 {name} 到 预演/。")
    if raw_path.exists() and raw_path.stat().st_size > 0 and not a.force:
        raise SystemExit(
            f"原始记录已存在：{raw_path}\n为避免混入旧数据，换 --raw 或加 --force。")
    if out_path.exists() and out_path.stat().st_size > 0 and not a.force:
        raise SystemExit(
            f"宽表已存在：{out_path}\n为避免覆盖人工判读，换 --out 或加 --force。")

    rows = read_manifest(a.manifest)
    validate_truth_before_call(rows)
    if not check_images(rows, allow_missing=a.allow_missing_images):
        # 预演时允许图片缺失，但调用会因找不到图而失败；给出明确提示。
        print("[预演] 图片缺失：请先运行 python3 make_fixture.py 生成夹具图。")
        return 2

    planned = sum(len(build_questions(r)) for r in rows) * len(CONFIGS)
    counter = CallCounter(a.counter, limit=a.limit)
    if counter.count + planned > counter.limit:
        raise SystemExit(
            f"额度不足：已有 {counter.count} 次 + 本轮 {planned} 次 > 上限 "
            f"{counter.limit} 次/组。先查循环调用，或向教师申请额度。")
    if counter.count:
        print(f"[提示] 计数器已有 {counter.count} 次，本轮 {planned} 次，"
              f"合计 {counter.count + planned}/{counter.limit}。")

    mock_data = load_mock(a.mock_answers) if mock_mode else None
    client = VLMClient(counter=counter, model="mock" if mock_mode else None,
                       mock_answer=None)
    if not mock_mode:
        try:
            client.preflight()
        except VLMConfigError as e:
            raise SystemExit(str(e))

    raw_path.parent.mkdir(parents=True, exist_ok=True)
    if raw_path.exists() and a.force:
        raw_path.write_text("", encoding="utf-8")
    records = {}
    n = 0
    print(f"{'预演（mock，非实测）' if mock_mode else '实测'}："
          f"{len(rows)} 张 × 2 配置，共 {planned} 次调用")
    try:
        for r in rows:
            pid = f"{int(r['照片id']):02d}" if r["照片id"].isdigit() else r["照片id"]
            for cfg in CONFIGS:
                for qid, question, truth in build_questions(r):
                    if mock_mode:
                        m = mock_answer_for(mock_data, pid, cfg, qid)
                        mock_answer = m["answer"]
                        yolo = mock_data["photos"][pid].get("yolo", r["_yolo"])
                    else:
                        mock_answer = None
                        yolo = r["_yolo"]
                    rec = client.describe(
                        image_path=str(r["_path"]),
                        question=question,
                        config=cfg,
                        yolo_labels=yolo,
                        photo_id=pid,
                        save_dir=a.save_dir,
                        mock_answer=mock_answer,
                    )
                    n += 1
                    record = {
                        "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
                        "run": "mock" if mock_mode else "real",
                        "photo_id": pid,
                        "config": cfg,
                        "config_cn": CONFIG_CN[cfg],
                        "question_id": qid,
                        "question": question,
                        "truth": truth,
                        "answer": rec["answer"],
                        "yolo": rec["yolo"],
                        "consistent": rec["consistent"],
                        "detail": rec["detail"],
                        "image_path": rec["image_path"],
                        "calls": rec["calls"],
                    }
                    with open(raw_path, "a", encoding="utf-8") as f:
                        f.write(json.dumps(record, ensure_ascii=False) + "\n")
                        f.flush()
                        os.fsync(f.fileno())
                    records[(pid, cfg, qid)] = rec
                    print(f"[{n:02d}/{planned}] {pid} {qid} {CONFIG_CN[cfg]} "
                          f"-> {rec['consistent']}")
    except (KeyboardInterrupt, Exception) as e:  # noqa: BLE001
        print(f"\n[中断] 已完成 {n}/{planned} 次；原始记录保留在 {raw_path}。",
              file=sys.stderr)
        if isinstance(e, KeyboardInterrupt):
            return 130
        print(f"[错误] {type(e).__name__}: {e}", file=sys.stderr)
        return 1

    out = write_wide_table(out_path, rows, records, mock_mode, mock_data)
    print(f"\n已写入宽表：{out}")
    print(f"已写入原始记录：{raw_path}")
    print(f"调用计数器：{a.counter}（本轮结束 {counter.count} 次）")
    if mock_mode:
        print("\n" + "=" * 64)
        print("预演（mock，非实测）：以上数字来自夹具回答，不得计入课堂实测表。")
        print("正式表未改动。下一步可运行：")
        print("  python3 make_arbitration.py --mock")
        print("=" * 64)
    else:
        print("\n下一步（人工判读，别让 VLM 的答案锚定你）：")
        print(f"  1. 打开 {out}，逐张看原图，填写：")
        print("     Q1无约束判读/Q1有约束判读（对/错）")
        print("     Q2无约束人工核对/Q2有约束人工核对（有/无/不确定）")
        print("     Q3无约束判读/Q3有约束判读（对/错，仅 5 张）")
        print("  2. 运行 python3 make_arbitration.py")
        print("  3. 运行 python3 make_report.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
