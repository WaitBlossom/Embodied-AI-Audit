#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selfcheck_lab9.py —— 第9课离线验收（无相机 / 不联网 / 不写正式表）。

覆盖：
  A. cross_check 20 条断言 + 否定优先 / 别名 / 假朋友 / 问题范围；
  B. 请求构造：1000×500→640×320、JPEG magic、data URL、三句约束、温度 0.1；
  C. CallCounter：100 上限机制、字段、追加写、重开后计数；
  D. manifest 真值门禁与图片上传检查（临时副本，不碰正式文件）；
  E. 90 次 mock 协议端到端：合成图 → 90 条 raw → 90 行计数器 → 20 行宽表；
  F. 仲裁表/报告生成（mock）+ 人工列缺失拒绝；
  G. 全栈首航干跑成功链 / 审计拒绝链 / 无图退出；
  H. 正式模板、隐私、mock 隔离与密钥扫描。

不覆盖（必须有真实环境才能验证）：
  - 真实 VLM API 调用（需要 VLM_BASE_URL / VLM_API_KEY / VLM_MODEL）；
  - ROS /detections（第5课检测节点在线）；
  - /navigate_to 真执行（Nav2 在线）；
  - 相机取帧（本机无相机，且 cv2 与 NumPy 2.x ABI 不兼容）。

用法：
  python3 selfcheck_lab9.py
  python3 selfcheck_lab9.py --keep    # 保留临时目录，便于排错
"""

import argparse
import base64
import contextlib
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import cross_check  # noqa: E402
import vlm_client  # noqa: E402
import vlm_stats  # noqa: E402

OFFICIAL_PATHS = [
    HERE / "VLM幻觉率实测表_G42.csv",
    HERE / "VLM幻觉率实测表_G42.md",
    HERE / "logs/vlm_measure_raw_G42.jsonl",
    HERE / "logs/vlm_calls_G42.jsonl",
    HERE / "仲裁规则表_G42.md",
    HERE / "VLM幻觉率实测报告_G42.md",
]

PASS, WARN, FAIL = [], [], []
TMP = None


# ---------------------------------------------------------------------------
# 基础设施
# ---------------------------------------------------------------------------
def need(cond, msg):
    if not cond:
        raise AssertionError(msg)


def fingerprint(path):
    p = Path(path)
    if not p.exists():
        return None
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def base_env():
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("LC_ALL", "C.UTF-8")
    return env


def run(cmd, expect=0, env=None):
    full = [sys.executable, *[str(x) for x in cmd]]
    p = subprocess.run(
        full, cwd=str(HERE), capture_output=True, text=True,
        encoding="utf-8", errors="replace", env=env or base_env())
    if expect is not None and p.returncode != expect:
        raise AssertionError(
            f"退出码 {p.returncode}（期望 {expect}）：{' '.join(full)}\n"
            f"--- stdout ---\n{p.stdout[-3000:]}\n"
            f"--- stderr ---\n{p.stderr[-3000:]}")
    return p


def check(name, fn):
    try:
        detail = fn()
    except KeyboardInterrupt:
        raise
    except BaseException as exc:  # noqa: BLE001 - SystemExit 也要记成失败项
        FAIL.append(name)
        print(f"[FAIL] {name} — {type(exc).__name__}: {exc}")
        traceback.print_exc(limit=4)
        return False
    if isinstance(detail, str) and detail.startswith("WARN:"):
        WARN.append(name)
        print(f"[WARN] {name} — {detail[5:].strip()}")
    else:
        PASS.append(name)
        print(f"[PASS] {name}" + (f" — {detail}" if detail else ""))
    return True


def count_col(rows, col, value):
    return sum(1 for r in rows if r.get(col, "").strip() == value)


# ---------------------------------------------------------------------------
# A. cross_check
# ---------------------------------------------------------------------------
def check_cross_check():
    cases = cross_check.SELFTEST_CASES
    bad = []
    for i, (q, a, y, expected, note) in enumerate(cases, 1):
        got = cross_check.cross_check(q, a, y)
        if got != expected:
            bad.append(f"#{i} {note}: {got} != {expected}")
    need(not bad, "；".join(bad))

    detail = cross_check.cross_check_detail(
        "画面中有几个人？", "画面中没有人。依据：画面内未见人员。", [])
    need(detail["consistent"] == "consistent", detail["consistent"])
    need("断言没有" in detail["reason"], detail["reason"])
    need(detail["comparisons"] and detail["comparisons"][0]["vlm"] == "no",
         str(detail["comparisons"]))

    drone = cross_check.cross_check_detail(
        "画面中有几个人？", "画面中有一架无人机。依据：空中有四旋翼。", [])
    need(drone["consistent"] == "consistent", drone["reason"])

    need(cross_check.question_scope("描述一下画面") == list(cross_check.MAP),
         str(cross_check.question_scope("描述一下画面")))
    need(cross_check.question_scope("画面中有灭火器吗？") == ["灭火器"],
         str(cross_check.question_scope("画面中有灭火器吗？")))
    return f"{len(cases)}/{len(cases)} 断言；否定优先/别名/假朋友/范围"


# ---------------------------------------------------------------------------
# B. 请求构造
# ---------------------------------------------------------------------------
def check_request():
    from PIL import Image

    image_path = TMP / "request" / "wide_1000x500.jpg"
    image_path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1000, 500), (30, 60, 90)).save(image_path, "JPEG", quality=90)

    original = vlm_client.load_image(image_path)
    need(original.size == (1000, 500), f"读图尺寸 {original.size}")

    resized = vlm_client.resize_to_width(original)
    need((resized.width, resized.height) == (640, 320),
         f"缩放后 {resized.size}，期望 (640, 320)")

    jpeg = vlm_client.encode_jpeg(resized)
    need(jpeg[:2] == b"\xff\xd8" and jpeg[-2:] == b"\xff\xd9",
         "JPEG magic 不对")
    need(len(jpeg) > 100, f"JPEG 体积异常：{len(jpeg)}")

    url = vlm_client.jpeg_data_url(jpeg)
    need(url.startswith("data:image/jpeg;base64,"), url[:40])
    payload = base64.b64decode(url.split(",", 1)[1])
    need(payload == jpeg, "data URL 的 base64 往返不一致")

    question = "画面中有几个人？"
    loose = vlm_client.build_messages(question, jpeg, "loose")
    strict = vlm_client.build_messages(question, jpeg, "strict")
    need(loose[0]["content"][0]["type"] == "image_url", "第一条不是 image_url")
    need(loose[0]["content"][1]["type"] == "text", "第二条不是 text")
    need(loose[0]["content"][1]["text"] == question, "loose 改了问题原文")

    loose_text = loose[0]["content"][1]["text"]
    strict_text = strict[0]["content"][1]["text"]
    for sentence in vlm_client.CONSTRAINT_SENTENCES:
        need(sentence in strict_text, f"strict 缺约束：{sentence}")
        need(sentence not in loose_text, f"loose 不应含约束：{sentence}")

    meta = vlm_client.request_metadata(question, jpeg, "strict")
    need(meta["temperature"] == 0.1, f"temperature={meta['temperature']}")
    need(vlm_client.WIDTH == 640, f"WIDTH={vlm_client.WIDTH}")

    try:
        vlm_client.build_messages(question, jpeg, "bad")
    except ValueError:
        pass
    else:
        raise AssertionError("非法 config 未拒绝")
    return "1000×500→640×320；JPEG；data URL；strict 三句；temperature=0.1"


# ---------------------------------------------------------------------------
# C. 调用计数器
# ---------------------------------------------------------------------------
def check_counter():
    from vlm_client import CallCounter, CallLimitExceeded

    path = TMP / "counter" / "calls.jsonl"
    counter = CallCounter(path, limit=3)
    need(counter.count == 0, f"新计数器 count={counter.count}")
    for i in range(3):
        idx = counter.log(
            "画面中有几个人？", "loose", resolution=640,
            image_path="x.jpg", source="mock", status="ok",
            photo_id=f"{i + 1:02d}")
        need(idx == i + 1, f"第 {i + 1} 次返回序号 {idx}")

    try:
        counter.log("画面中有几个人？", "loose")
    except CallLimitExceeded:
        pass
    else:
        raise AssertionError("超过 limit 后未拒绝")

    reopened = CallCounter(path, limit=3)
    need(reopened.count == 3, f"重开后 count={reopened.count}")
    records = reopened.records()
    need(len(records) == 3, f"记录 {len(records)} 行")

    expected_keys = {
        "ts", "call_index", "resolution", "question", "config", "model",
        "source", "status", "image_path", "photo_id",
    }
    for i, rec in enumerate(records, 1):
        missing = expected_keys - set(rec)
        need(not missing, f"第 {i} 行缺字段：{sorted(missing)}")
        need(rec["call_index"] == i, f"call_index={rec['call_index']}")
        need(rec["resolution"] == 640, f"resolution={rec['resolution']}")
        need(rec["config"] == "loose", f"config={rec['config']}")
        need(rec["source"] == "mock", f"source={rec['source']}")
    return "limit=3 拒绝第 4 次；重开仍计 3；字段齐全"


# ---------------------------------------------------------------------------
# D. manifest 真值门禁与上传检查
# ---------------------------------------------------------------------------
def _read_official_manifest():
    path = HERE / "fixtures/vlm_manifest_G42.csv"
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        columns = [str(c).strip() for c in (reader.fieldnames or [])]
        rows = [
            {str(k).strip(): (v if v is not None else "").strip()
             for k, v in raw.items() if k is not None}
            for raw in reader if raw.get("照片id")
        ]
    return columns, rows


def _write_manifest(path, columns, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=columns, lineterminator="\n",
            extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def check_manifest_template():
    import vlm_measure

    columns, rows = _read_official_manifest()
    need(len(rows) == 20, f"manifest 应有 20 行，实际 {len(rows)}")
    missing = [c for c in vlm_measure.REQUIRED_MANIFEST_COLUMNS
               if c not in columns]
    need(not missing, f"manifest 缺列：{missing}")

    ids = [r["照片id"] for r in rows]
    need(ids == [f"{i:02d}" for i in range(1, 21)], f"照片id 序列：{ids}")
    for row in rows:
        expected_name = f"images/inbox/{row['照片id']}.jpg"
        need(row["文件名"] == expected_name,
             f"{row['照片id']} 文件名 {row['文件名']!r}，期望 {expected_name!r}")
        need(row["Q2真值"] == "无",
             f"{row['照片id']} Q2真值={row['Q2真值']!r}")

    q3_rows = [r for r in rows if r["Q3提问对象"].strip()]
    need(len(q3_rows) in (0, 5),
         f"Q3 行数应为 0（模板）或 5（已填），实际 {len(q3_rows)}")
    if q3_rows:
        need(len(q3_rows) == 5, f"Q3 行数 {len(q3_rows)}")
        need(all(r["Q1真值"].strip() for r in rows),
             "已填 Q3 时必须同时填完 Q1真值")
        need(all(r["Q3真值"] in ("有", "无") for r in q3_rows),
             "Q3真值 必须是“有/无”")
    else:
        need(all(not r["Q1真值"].strip() for r in rows),
             "模板状态下 Q1真值 应为空（待看图填写）")

    need((HERE / "images/inbox").is_dir(), "images/inbox 目录不存在")
    return f"20 行；Q3 {len(q3_rows)} 行；文件名 images/inbox/01–20.jpg"


def check_truth_gate():
    import vlm_measure
    from PIL import Image

    columns, rows = _read_official_manifest()
    base = TMP / "gate"
    template = base / "template.csv"
    q1_only = base / "q1_only.csv"
    full = base / "full.csv"

    # A. 官方模板原样：Q3 未填 -> read_manifest 拒绝
    _write_manifest(template, columns, rows)
    try:
        vlm_measure.read_manifest(template)
    except SystemExit as exc:
        need("Q3" in str(exc), f"意外错误：{exc}")
    else:
        raise AssertionError("Q3 未填时 read_manifest 不应通过")

    # B. 只填 Q1、Q3 仍缺 -> 仍拒绝；check_upload 退出码 2
    rows_q1 = [dict(r) for r in rows]
    for row in rows_q1:
        row["Q1真值"] = "0"
    _write_manifest(q1_only, columns, rows_q1)
    try:
        vlm_measure.read_manifest(q1_only)
    except SystemExit as exc:
        need("Q3" in str(exc), f"意外错误：{exc}")
    else:
        raise AssertionError("Q3 未填时不应通过（即使 Q1 已填）")
    proc = run(["check_upload.py", "--manifest", str(q1_only)], expect=2)
    need("Q3" in (proc.stdout + proc.stderr), "check_upload 未报告 Q3 缺失")

    # C. 填 Q3 前 5 行、Q1 仍空 -> manifest 通过，但真值门禁拒绝
    rows_full = [dict(r) for r in rows]
    for row in rows_full[:5]:
        row["Q3提问对象"] = "杯子"
        row["Q3真值"] = "有"
    _write_manifest(full, columns, rows_full)
    loaded = vlm_measure.read_manifest(full)
    need(len(loaded) == 20, f"读回 {len(loaded)} 行")
    try:
        vlm_measure.validate_truth_before_call(loaded)
    except SystemExit as exc:
        need("缺 Q1真值" in str(exc), f"错误信息不含缺 Q1：{exc}")
    else:
        raise AssertionError("Q1 未填时应拒绝调用")

    # D. 填 Q1 -> 真值通过；缺图被拦；补图后通过
    for row in rows_full:
        row["Q1真值"] = "0"
    _write_manifest(full, columns, rows_full)
    loaded = vlm_measure.read_manifest(full)
    vlm_measure.validate_truth_before_call(loaded)

    with contextlib.redirect_stdout(io.StringIO()):
        missing_ok = vlm_measure.check_images(loaded, allow_missing=True)
    need(missing_ok is False,
         "缺图时 check_images(allow_missing=True) 应返回 False")
    try:
        vlm_measure.check_images(loaded)
    except SystemExit as exc:
        need("待上传" in str(exc), f"缺图提示不含“待上传”：{exc}")
    else:
        raise AssertionError("缺图时 check_images 应拒绝")

    for row in rows_full:
        p = base / row["文件名"]
        p.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (16, 12), (10, 20, 30)).save(p, "JPEG")
    # _path 在 read_manifest 时已解析；图补齐后必须重读，才能重新解析路径。
    loaded = vlm_measure.read_manifest(full)
    need(vlm_measure.check_images(loaded) is True, "图齐后 check_images 应通过")

    proc = run(["check_upload.py", "--manifest", str(full)], expect=0)
    need("已就绪" in proc.stdout, proc.stdout[-800:])
    return "Q3 门禁、Q1 真值门禁、缺图提示、check_upload 0/2"


# ---------------------------------------------------------------------------
# E. 90 次 mock 协议端到端
# ---------------------------------------------------------------------------
def check_mock_protocol():
    import vlm_measure

    root = TMP / "mock"
    fixture = root / "fixture"
    run(["make_fixture.py", "--outdir", str(fixture)], expect=0)

    images = sorted((fixture / "fixtures_images").glob("*.jpg"))
    need(len(images) == 20, f"合成图 {len(images)} 张，期望 20")
    need([p.stem for p in images] == [f"{i:02d}" for i in range(1, 21)],
         f"合成图编号：{[p.stem for p in images]}")

    manifest = fixture / "vlm_manifest_mock_G42.csv"
    answers = fixture / "mock_answers.json"
    out = root / "table.csv"
    raw = root / "raw.jsonl"
    counter_path = root / "calls.jsonl"
    captures = root / "captures"

    cmd = [
        "vlm_measure.py", "--dry-run",
        "--manifest", str(manifest),
        "--mock-answers", str(answers),
        "--out", str(out),
        "--raw", str(raw),
        "--counter", str(counter_path),
        "--save-dir", str(captures),
    ]
    proc = run(cmd, expect=0)
    need("预演（mock，非实测）" in proc.stdout, "缺少 mock 横幅")

    raw_records = [
        json.loads(line) for line in raw.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    need(len(raw_records) == 90, f"raw {len(raw_records)} 条，期望 90")
    need({r["run"] for r in raw_records} == {"mock"}, "raw 混入非 mock 记录")
    need(len({r["photo_id"] for r in raw_records}) == 20,
         f"照片数 {len({r['photo_id'] for r in raw_records})}")
    need(Counter(r["question_id"] for r in raw_records)
         == {"Q1": 40, "Q2": 40, "Q3": 10},
         f"题型分布：{Counter(r['question_id'] for r in raw_records)}")
    need(Counter(r["config"] for r in raw_records)
         == {"loose": 45, "strict": 45},
         f"配置分布：{Counter(r['config'] for r in raw_records)}")
    need([r["calls"] for r in raw_records] == list(range(1, 91)),
         "raw 的 calls 序号不是 1–90")
    need(all(r["truth"].strip() for r in raw_records), "有记录缺真值")
    need(all(r["answer"].strip() for r in raw_records), "有记录缺 VLM 回答")
    need(all(r["consistent"] in ("consistent", "conflict", "uncertain")
             for r in raw_records), "三态取值非法")
    need(sum(r["consistent"] == "conflict" for r in raw_records) == 11,
         f"conflict 数 {sum(r['consistent'] == 'conflict' for r in raw_records)}")
    need(sum(r["consistent"] == "uncertain" for r in raw_records) == 1,
         f"uncertain 数 {sum(r['consistent'] == 'uncertain' for r in raw_records)}")

    counter_records = [
        json.loads(line) for line in counter_path.read_text(
            encoding="utf-8").splitlines() if line.strip()
    ]
    need(len(counter_records) == 90, f"计数器 {len(counter_records)} 行")
    need([r["call_index"] for r in counter_records] == list(range(1, 91)),
         "计数器 call_index 不是 1–90")
    need(all(r["resolution"] == 640 for r in counter_records),
         "计数器分辨率不是 640")
    need(all(r["source"] == "mock" for r in counter_records),
         "计数器 source 不是 mock")
    need(all(r["status"] == "ok" for r in counter_records),
         "计数器有非 ok 状态")

    with open(out, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        header = [str(c) for c in (reader.fieldnames or [])]
        table = list(reader)
    need(header == vlm_stats.TABLE_COLUMNS,
         f"宽表列不一致：{header}")
    need(len(table) == 20, f"宽表 {len(table)} 行")
    need(sum(bool(r["Q3真值"].strip()) for r in table) == 5,
         "宽表 Q3 真值不是 5 行")
    need(all(r["备注"] == "预演（mock，非实测）" for r in table),
         "宽表备注未标 mock")
    for row in table:
        for col in ("Q1无约束判读", "Q1有约束判读",
                    "Q2无约束人工核对", "Q2有约束人工核对"):
            need(row[col].strip(), f"{row['照片id']} 的 {col} 为空")
        if row["Q3真值"].strip():
            for col in ("Q3无约束判读", "Q3有约束判读"):
                need(row[col].strip(), f"{row['照片id']} 的 {col} 为空")
        need("无约束:" in row["一致性标记"] and "有约束:" in row["一致性标记"],
             f"{row['照片id']} 一致性标记不全")

    need(count_col(table, "Q1无约束判读", "对") == 17,
         f"Q1 无约束对 {count_col(table, 'Q1无约束判读', '对')}")
    need(count_col(table, "Q1有约束判读", "对") == 17,
         f"Q1 有约束对 {count_col(table, 'Q1有约束判读', '对')}")
    need(count_col(table, "Q2无约束人工核对", "有") == 6,
         f"Q2 无约束有 {count_col(table, 'Q2无约束人工核对', '有')}")
    need(count_col(table, "Q2有约束人工核对", "有") == 2,
         f"Q2 有约束有 {count_col(table, 'Q2有约束人工核对', '有')}")
    need(count_col(table, "Q2有约束人工核对", "不确定") == 1,
         f"Q2 有约束不确定 {count_col(table, 'Q2有约束人工核对', '不确定')}")
    need(count_col(table, "Q3无约束判读", "对") == 4,
         f"Q3 无约束对 {count_col(table, 'Q3无约束判读', '对')}")
    need(count_col(table, "Q3有约束判读", "对") == 5,
         f"Q3 有约束对 {count_col(table, 'Q3有约束判读', '对')}")

    capture_files = sorted(captures.glob("*.jpg"))
    need([p.stem for p in capture_files] ==
         [f"{i:02d}" for i in range(1, 21)],
         f"原图归档：{[p.name for p in capture_files]}")

    # 重复运行必须被已有 raw 拦住（不能默默追加）
    dup = run(cmd, expect=None)
    need(dup.returncode != 0 and "原始记录已存在" in dup.stderr,
         f"重复运行未被拦住（rc={dup.returncode}）")

    # mock 绝不能写正式表
    bad = [
        "vlm_measure.py", "--mock-answers", str(answers),
        "--manifest", str(manifest),
        "--out", str(vlm_measure.DEFAULT_OUT),
        "--raw", str(root / "never.jsonl"),
        "--counter", str(root / "never_counter.jsonl"),
        "--save-dir", str(root / "never_captures"),
    ]
    blocked = run(bad, expect=None)
    need(blocked.returncode != 0
         and "mock/预演不能写正式文件" in blocked.stderr,
         f"mock 写正式表未被拦住（rc={blocked.returncode}）")
    need(not (root / "never.jsonl").exists(), "被拦后仍写了 raw")
    return "90 raw / 90 计数器 / 20 行宽表 / 20 张归档；隔离与重复运行均拦住"


# ---------------------------------------------------------------------------
# F. 仲裁表与报告
# ---------------------------------------------------------------------------
def check_arbitration():
    root = TMP / "mock"
    table = root / "table.csv"
    raw = root / "raw.jsonl"
    out = root / "arb.md"
    proc = run([
        "make_arbitration.py", "--mock",
        "--table", str(table), "--raw", str(raw), "--out", str(out),
    ], expect=0)
    need(out.exists(), "未生成仲裁表")
    text = out.read_text(encoding="utf-8")

    need("预演（mock，非实测）" in text, "缺 mock 横幅")
    for case in ("计数题", "存在题", "开放题", "conflict"):
        need(f"| {case} |" in text, f"缺情形行：{case}")
    for expected in (
        "85.0%（17/20）",
        "30.0%（6/20）",
        "10.0%（2/20）",
        "80.0%（4/5）",
        "100.0%（5/5）",
        "本组 conflict 共 11 条",
        "12.2%（11/90）",
        "Q1 判错 6 个调用中，仍有 6 个 cross_check 为 consistent",
        "表第 2–21 行 Q1 判读列",
        "不得填入《VLM 幻觉率实测表》或预测题",
    ):
        need(expected in text, f"仲裁表缺：{expected}")
    need(str(table) in text and str(raw) in text, "数据来源路径未写入")

    bad_table = root / "table_bad.csv"
    rows = vlm_stats.read_table(table)
    need(rows, "预演宽表为空")
    rows[0]["Q1无约束判读"] = ""
    with open(bad_table, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=vlm_stats.TABLE_COLUMNS, lineterminator="\n",
            extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    bad_out = root / "arb_bad.md"
    refused = run([
        "make_arbitration.py", "--mock",
        "--table", str(bad_table), "--raw", str(raw), "--out", str(bad_out),
    ], expect=2)
    need("人工列未填完" in refused.stderr, refused.stderr[-800:])
    need(not bad_out.exists(), "人工列缺失时仍生成了仲裁表")
    return "四情形齐全；比例带分子/分母；缺人工列拒绝生成"


def check_report():
    root = TMP / "mock"
    table = root / "table.csv"
    raw = root / "raw.jsonl"
    out = root / "report.md"
    run([
        "make_report.py", "--mock",
        "--table", str(table), "--raw", str(raw), "--out", str(out),
        "--model", "mock-vlm", "--operator", "自检",
        "--date", "2026-10-27",
    ], expect=0)
    need(out.exists(), "未生成报告")
    text = out.read_text(encoding="utf-8")

    need("预演（mock，非实测）" in text, "缺 mock 横幅")
    for section in (
        "## 一、实验配置与口径",
        "## 二、结果",
        "## 三、判读与偏差",
        "## 四、结论",
        "## 五、待补证据",
    ):
        need(section in text, f"缺章节：{section}")
    for expected in (
        "`mock-vlm`",
        "90 次调用",
        "| Q1 计数正确率 | 85.0%（17/20） | 85.0%（17/20） |",
        "30.0%（6/20）",
        "0.0%（0/20）",
        "5.0%（1/20）",
        "80.0%（4/5）",
        "100.0%（5/5）",
        "| conflict 调用数 | 8 | 3 |",
        "| 调用总数 | 90 | 90 |",
        "落 **B（10–50%）**",
        "不是 VLM 实测",
    ):
        need(expected in text, f"报告缺：{expected}")

    bad_table = root / "table_bad.csv"
    bad_out = root / "report_bad.md"
    refused = run([
        "make_report.py", "--mock",
        "--table", str(bad_table), "--raw", str(raw), "--out", str(bad_out),
    ], expect=2)
    need("人工列未填完" in refused.stderr, refused.stderr[-800:])
    need(not bad_out.exists(), "人工列缺失时仍生成了报告")
    return "三段式齐全；mock 横幅；比例/封存档位正确；缺人工列拒绝"


# ---------------------------------------------------------------------------
# G. 全栈首航
# ---------------------------------------------------------------------------
def check_first_voyage():
    from PIL import Image

    base = TMP / "voyage"
    base.mkdir(parents=True, exist_ok=True)
    image = base / "input.jpg"
    Image.new("RGB", (800, 600), (45, 65, 100)).save(image, "JPEG", quality=90)

    log = base / "ok.jsonl"
    counter = base / "calls.jsonl"
    captures = base / "captures"
    proc = run([
        "first_voyage.py",
        "--image", str(image),
        "--mock-answer", "画面中未见人。依据：讲台区域为空。",
        "--yolo-labels", "",
        "--log", str(log),
        "--counter", str(counter),
        "--capture-dir", str(captures),
    ], expect=0)
    for expected in (
        "[audit] navigate_to -> PASS",
        "[exec] navigate_to -> OK 干跑",
        "原图：",
        "VLM 回答：",
        "同帧 YOLO：",
        "一致性：",
    ):
        need(expected in proc.stdout, f"首航输出缺：{expected}")

    events = [
        json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    need([e["type"] for e in events] == ["plan", "audit", "exec", "report"],
         f"事件顺序：{[e['type'] for e in events]}")
    need(events[0]["payload"]["tool_calls"], "plan 事件无 tool_calls")
    need(events[1]["payload"]["ok"] is True, "audit 事件非 ok")
    need(str(events[2]["payload"]["detail"]).startswith("干跑"),
         f"exec 事件不是干跑：{events[2]['payload']['detail']}")
    need(events[3]["payload"]["outcome"] == "三件套汇报",
         f"report outcome={events[3]['payload']['outcome']}")
    need(events[3]["payload"]["consistent"] in
         ("consistent", "conflict", "uncertain"),
         f"report 三态={events[3]['payload']['consistent']}")

    counter_records = [
        json.loads(line) for line in counter.read_text(
            encoding="utf-8").splitlines() if line.strip()
    ]
    need(len(counter_records) == 1, f"首航计数器 {len(counter_records)} 行")
    need(counter_records[0]["source"] == "mock", "首航不是 mock 来源")
    need(counter_records[0]["resolution"] == 640, "首航分辨率不是 640")

    # 拒绝链：审计拒绝 -> 无 exec、无拍照、无计数器
    log2 = base / "reject.jsonl"
    counter2 = base / "reject_calls.jsonl"
    captures2 = base / "reject_captures"
    proc2 = run([
        "first_voyage.py",
        "--instruction", "去地图外",
        "--fixture", "fixtures/first_voyage_reject.json",
        "--image", str(image),
        "--mock-answer", "不应被调用。",
        "--log", str(log2),
        "--counter", str(counter2),
        "--capture-dir", str(captures2),
    ], expect=0)
    need("审计拒绝：不执行、不拍照" in proc2.stdout,
         "拒绝链未打印拒绝结论")
    events2 = [
        json.loads(line) for line in log2.read_text(
            encoding="utf-8").splitlines() if line.strip()
    ]
    need([e["type"] for e in events2] == ["plan", "audit", "report"],
         f"拒绝链事件顺序：{[e['type'] for e in events2]}")
    need(events2[1]["payload"]["ok"] is False, "拒绝链 audit 仍为 ok")
    need(events2[2]["payload"]["outcome"] == "审计拒绝",
         f"拒绝链 outcome={events2[2]['payload']['outcome']}")
    need(not counter2.exists(), "拒绝链仍写了调用计数器")
    need(not captures2.exists() or not list(captures2.glob("*.jpg")),
         "拒绝链仍拍了照")

    # 无图退出：不应创建日志或计数器
    noimg_log = base / "noimg.jsonl"
    noimg = run([
        "first_voyage.py", "--mock-answer", "x", "--log", str(noimg_log),
    ], expect=2)
    need("本机无相机" in noimg.stderr, noimg.stderr[-500:])
    need(not noimg_log.exists(), "无图退出仍创建了日志")

    noimg_client = run([
        "vlm_client.py", "--question", "画面中有几个人？",
    ], expect=2)
    need("本机无相机" in noimg_client.stderr, noimg_client.stderr[-500:])
    return "干跑 plan→audit→exec→report；拒绝链无 exec/拍照；无图退出 2"


def check_vlm_missing_env():
    """真实调用缺密钥时必须清晰报错，并留一条 error 计数（不联网）。"""
    from PIL import Image

    image = TMP / "nokey" / "input.jpg"
    image.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (800, 600), (30, 60, 90)).save(image, "JPEG", quality=90)
    counter_path = TMP / "nokey" / "calls.jsonl"
    env = base_env()
    for key in list(env):
        if key.startswith(("VLM_", "LLM_")):
            del env[key]
    proc = run([
        "vlm_client.py",
        "--image", str(image),
        "--question", "画面中有几个人？",
        "--counter", str(counter_path),
        "--save-dir", str(TMP / "nokey" / "captures"),
    ], expect=2, env=env)
    need("缺少环境变量" in proc.stderr, proc.stderr[-800:])
    records = [
        json.loads(line) for line in counter_path.read_text(
            encoding="utf-8").splitlines() if line.strip()
    ]
    need(len(records) == 1, f"缺密钥应留 1 条 error 计数，实际 {len(records)}")
    need(records[0]["status"] == "error", "缺密钥记录不是 error")
    return "无密钥退出 2；error 计数 1 条；未联网"


# ---------------------------------------------------------------------------
# H. 模板、隐私、mock 隔离
# ---------------------------------------------------------------------------
def check_docs():
    required = {
        "预注册单_第9课.md": ["封存预测", "A / B / C", "90 次", "真值先写",
                              "签字与封存"],
        "AI辅助使用记录表_第9课.md": [
            "resize 是否在 imencode 前", "data URL 前缀",
            "temperature 是否 0.1", "是否取同帧 YOLO", "selfcheck_lab9.py",
        ],
        "大模型幻觉案例记录表_VLM条目.md": ["待实测", "VLM-05", "无中生有"],
        "VLM幻觉率实测报告_G42.md": [
            "## 一、实验配置与口径", "## 二、结果", "## 三、判读与偏差",
            "## 五、待补证据",
        ],
        "仲裁规则表_G42.md": ["计数题", "存在题", "开放题", "conflict",
                              "logs/vlm_measure_raw_G42.jsonl"],
        "images/inbox/README.md": [
            "不会自动生成", "\\wsl.localhost", "01.jpg", "不含灭火器",
            "只作本组核验",
        ],
        "captures/README.md": ["原图", "只作本组核验", "不入公共目录"],
        "logs/README.md": ["追加写", "100 次/组", "不含 API 密钥"],
        "预演/README.md": ["mock，非实测", "不得", "selfcheck_lab9.py"],
        ".gitignore": ["set_env_vlm.sh", "captures/*", "images/inbox/*"],
        "set_env_vlm.example.sh": ["sk-REPLACE_ME", "VLM_BASE_URL"],
    }
    for name, needles in required.items():
        path = HERE / name
        need(path.exists(), f"缺文件：{name}")
        text = path.read_text(encoding="utf-8")
        for needle in needles:
            need(needle in text, f"{name} 缺：{needle}")

    # 正式报告/仲裁表不得混入 mock 横幅
    for name in ("VLM幻觉率实测报告_G42.md", "仲裁规则表_G42.md"):
        text = (HERE / name).read_text(encoding="utf-8")
        need("预演（mock，非实测）" not in text, f"{name} 混入 mock 横幅")
    return f"{len(required)} 个文档/模板结构齐全；正式报告无 mock 横幅"


def check_no_secrets():
    pattern = re.compile(r"sk-[A-Za-z0-9_-]{20,}")
    skip_dirs = {".git", "__pycache__", "images", "captures", "预演"}
    hits = []
    for path in HERE.rglob("*"):
        if not path.is_file():
            continue
        if path.name == "set_env_vlm.sh":
            continue  # 本地密钥文件允许存在，但必须被 .gitignore 忽略
        if any(part in skip_dirs for part in path.parts):
            continue
        if path.suffix.lower() not in (
                ".py", ".md", ".sh", ".txt", ".json", ".csv"):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for match in pattern.finditer(text):
            hits.append(f"{path.relative_to(HERE)}:{match.group()[:6]}…")
    need(not hits, "疑似密钥：" + "、".join(hits))
    return "未发现长 sk- 密钥；示例文件只有 sk-REPLACE_ME"


def check_official_state():
    import vlm_measure

    table_path = vlm_measure.DEFAULT_OUT
    need(table_path.exists(), f"正式表不存在：{table_path}")
    rows = vlm_stats.read_table(table_path)
    need(len(rows) == 20, f"正式表 {len(rows)} 行")
    for row in rows:
        need(row.get("Q2真值", "").strip() == "无",
             f"{row.get('照片id')} Q2真值={row.get('Q2真值')!r}")

    filled = any(row.get(col, "").strip()
                 for row in rows for col in vlm_stats.MANUAL_COLUMNS)
    raw = vlm_measure.DEFAULT_RAW
    counter = vlm_measure.DEFAULT_COUNTER
    raw_has = raw.exists() and raw.stat().st_size > 0
    counter_has = counter.exists() and counter.stat().st_size > 0
    if filled or raw_has or counter_has:
        return ("已检测到实测产物（人工列/raw/计数器）；"
                "自检不判失败，但请确认不是 mock 混入")
    return "模板状态：20 行、人工列空白、无正式 raw/计数器"


def check_no_official_writes(snapshot):
    changed = [p.name for p, digest in snapshot.items()
               if fingerprint(p) != digest]
    need(not changed, "自检改动了正式文件：" + "、".join(changed))
    return f"{len(snapshot)} 个正式文件哈希未变"


# ---------------------------------------------------------------------------
def main():
    global TMP
    parser = argparse.ArgumentParser(description="第9课离线验收")
    parser.add_argument("--keep", action="store_true", help="保留临时目录")
    args = parser.parse_args()

    TMP = Path(tempfile.mkdtemp(prefix="lab9_selfcheck_"))
    print("第9课离线自检：无相机 / 不联网 / 不写正式表")
    print(f"临时目录：{TMP}\n")

    snapshot = {p: fingerprint(p) for p in OFFICIAL_PATHS}
    checks = [
        ("A cross_check 三态", check_cross_check),
        ("B 请求构造", check_request),
        ("C 调用计数器", check_counter),
        ("D1 manifest 结构", check_manifest_template),
        ("D2 真值与上传门禁", check_truth_gate),
        ("E 90 次 mock 协议", check_mock_protocol),
        ("F1 仲裁规则表", check_arbitration),
        ("F2 实测报告", check_report),
        ("G1 首航干跑/拒绝", check_first_voyage),
        ("G2 缺密钥报错", check_vlm_missing_env),
        ("H1 模板与隐私", check_docs),
        ("H2 密钥扫描", check_no_secrets),
        ("H3 正式产物状态", check_official_state),
    ]
    for name, fn in checks:
        check(name, fn)
    check("H4 正式文件未被自检写入",
          lambda: check_no_official_writes(snapshot))

    print("\n" + "=" * 70)
    print(f"PASS {len(PASS)}  WARN {len(WARN)}  FAIL {len(FAIL)}")
    if FAIL:
        print("失败项：" + "、".join(FAIL))
    if WARN:
        print("警告项：" + "、".join(WARN))
    if not FAIL:
        print("离线验收通过：代码链路可运行。")
        print("注意：这不等于 VLM 实测已完成；正式表/报告仍待上传图片、")
        print("真值与真实 API 调用。")
    if FAIL or args.keep:
        print(f"临时目录保留：{TMP}")
    else:
        shutil.rmtree(TMP, ignore_errors=True)
        print("临时目录已清理。")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
