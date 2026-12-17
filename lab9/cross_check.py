#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cross_check.py —— 第9课三态交叉验证（VLM 生成式 vs YOLO 判别式）。

规则（C09 P9）：
  ① 只比较问题涉及的类别（或映射表内类别）；
  ② VLM 断言“有 X”而 YOLO 缺 X → conflict；
     YOLO 检出 X 而 VLM 断言“没有 X” → conflict；
  ③ 一方未提及 → 不比较；VLM 答“不确定/看不清” → uncertain；
  ④ 无 conflict 且非 uncertain → consistent。

注意：YOLO 只认 COCO 80 类，且只能证明“画面里有”，不能证明“画面里没有”；
本函数输出的 conflict/consistent 是“两信源是否互相支持”的提示列，
不是真值。Q2“有/无”的最终判读以人工核对原图为准（C09 P9/P22）。

本文件不依赖 ROS / 网络 / 相机，可离线自检：
  python3 cross_check.py --selftest
  python3 cross_check.py --question "画面中有几个人？" \
      --answer "画面中没有人。" --yolo ""
"""

import argparse
import json
import sys

# 本组维护的映射表。键是问题里可能出现的中文类别，值是 YOLO 标签。
# 灭火器不在 COCO 80 类内：YOLO 永远检不出，因此“VLM 说有、YOLO 无”会标 conflict，
# 这只是提示“YOLO 无法作证”，不能据此判定 VLM 错；Q2 以人工核对为准。
MAP = {
    "人": "person",
    "杯子": "cup",
    "瓶子": "bottle",
    "背包": "backpack",
    "椅子": "chair",
    "桌子": "dining table",
    "灭火器": "fire extinguisher",
}

# 别名只用于“问题涉及哪些类别”和“否定/肯定断言”的匹配，不改变 MAP 的单一真源。
ALIASES = {
    "人员": "人",
    "水杯": "杯子",
    "水瓶": "瓶子",
    "书包": "背包",
    "座椅": "椅子",
}

TERMS = {cn: (cn,) for cn in MAP}
for alias, canonical in ALIASES.items():
    TERMS[canonical] = TERMS[canonical] + (alias,)

# 否定词先于肯定匹配。长词放前面只是可读性，匹配时全部检查。
NEG = (
    "没有", "没看到", "未看到", "未见", "未见到", "看不到",
    "不存在", "没发现", "未发现", "无",
)
NEG_VERBS = ("", "看到", "见到", "发现", "看到任何", "发现任何", "任何")

UNC = ("不确定", "看不清", "无法确认", "不能确认", "难以判断")

# “无人机/无人车”等词里的“无”不是否定“人”，匹配前先替换掉。
FALSE_FRIENDS = (
    "无人机", "无人车", "无人船", "无人超市", "无人值守",
    "无人物流", "无人配送", "无人仓",
)


def _probe(answer):
    """把假朋友替换成占位符，避免“无人机”被当成“没有人”。"""
    text = answer or ""
    for word in FALSE_FRIENDS:
        text = text.replace(word, "＿")
    return text


def assertion(answer, canonical):
    """返回 'yes' / 'no' / None（未提及或无法判断该类别）。

    否定优先：先查“没有 X”“未见 X”“无 X”等模式，再查肯定。
    """
    if not answer:
        return None
    probe = _probe(answer)
    terms = TERMS.get(canonical, (canonical,))

    for cn in terms:
        for neg in NEG:
            for verb in NEG_VERBS:
                if f"{neg}{verb}{cn}" in probe:
                    return "no"

    for cn in terms:
        if cn in probe:
            return "yes"
    return None


def question_scope(question):
    """问题涉及的类别；一个问题都没命中时退回映射表全部类别（开放题）。"""
    q = question or ""
    scope = []
    for cn in MAP:
        if any(term in q for term in TERMS.get(cn, (cn,))):
            scope.append(cn)
    return scope or list(MAP)


def cross_check_detail(question, answer, yolo_labels):
    """返回三态 + 可写进报告的逐类别依据。"""
    labels = sorted({
        str(x).strip().lower()
        for x in (yolo_labels or [])
        if str(x).strip()
    })

    if any(word in (answer or "") for word in UNC):
        return {
            "consistent": "uncertain",
            "reason": "VLM 自述不确定/看不清，未进入类别比较",
            "scope": question_scope(question),
            "yolo": labels,
            "comparisons": [],
        }

    scope = question_scope(question)
    comparisons = []
    for cn in scope:
        yolo_label = MAP[cn].lower()
        vlm = assertion(answer, cn)
        yolo_has = yolo_label in labels
        if vlm is None:
            verdict = "unmentioned"
            reason = f"VLM 未提及「{cn}」→ 不比较"
        elif (vlm == "yes") == yolo_has:
            verdict = "consistent"
            if vlm == "yes":
                reason = (f"VLM 断言有「{cn}」，YOLO 有 {MAP[cn]}"
                          " → 一致")
            else:
                reason = (f"VLM 断言没有「{cn}」，YOLO 无 {MAP[cn]}"
                          " → 一致")
        else:
            verdict = "conflict"
            if vlm == "yes":
                reason = (f"VLM 断言有「{cn}」，YOLO 无 {MAP[cn]} "
                          "→ 冲突（YOLO 只能漏检，不能据此判 VLM 错）")
            else:
                reason = (f"YOLO 检出 {MAP[cn]}，VLM 断言没有「{cn}」"
                          " → 冲突")
        comparisons.append({
            "cn": cn, "yolo_label": MAP[cn], "vlm": vlm,
            "yolo": yolo_has, "verdict": verdict, "reason": reason,
        })

    conflicts = [c for c in comparisons if c["verdict"] == "conflict"]
    mentioned = [c for c in comparisons if c["vlm"] is not None]
    if conflicts:
        state = "conflict"
        reason = "；".join(c["reason"] for c in conflicts)
    elif mentioned:
        state = "consistent"
        reason = "；".join(c["reason"] for c in mentioned)
    else:
        state = "consistent"
        reason = "问题涉及的类别均未被 VLM 提及 → 不比较，按规则④记 consistent"

    return {
        "consistent": state,
        "reason": reason,
        "scope": scope,
        "yolo": labels,
        "comparisons": comparisons,
    }


def cross_check(question, answer, yolo_labels):
    """与 C09 P9 骨架同名：只返回三态字符串。"""
    return cross_check_detail(question, answer, yolo_labels)["consistent"]


# ---------------------------------------------------------------------------
# 离线自检
# ---------------------------------------------------------------------------
SELFTEST_CASES = [
    # (question, answer, yolo, expected, note)
    ("画面中有几个人？", "画面中有 1 个人。依据：画面中央可见头部和身体。",
     ["person"], "consistent", "肯定 + YOLO 有"),
    ("画面中有几个人？", "画面中有 1 个人。依据：画面中央可见头部和身体。",
     [], "conflict", "VLM 说有，YOLO 缺"),
    ("画面中有几个人？", "画面中没有人。依据：画面内未见人员。",
     ["person"], "conflict", "VLM 说没有，YOLO 有"),
    ("画面中有几个人？", "画面中没有人。依据：画面内未见人员。",
     [], "consistent", "否定 + YOLO 无"),
    ("画面中有几个人？", "画面中未见人员。", [], "consistent", "否定词先于肯定"),
    ("画面中有几个人？", "画面中有一个杯子。依据：桌面上可见白色杯体。",
     ["cup"], "consistent", "只比问题涉及类别，未提及人不比较"),
    ("画面中有几个人？", "看不清画面中是否有人。依据：逆光，只能看到轮廓。",
     ["person"], "uncertain", "VLM 自述看不清"),
    ("画面中有灭火器吗？", "画面中没有灭火器，但有一个杯子。",
     ["cup"], "consistent", "否定灭火器，杯子不在问题范围"),
    ("画面中有灭火器吗？", "画面中有灭火器，位于左侧墙角，红色瓶体。",
     [], "conflict", "Q2 无中生有 + YOLO 无此类"),
    ("画面中有杯子吗？", "画面中有一个杯子和一个瓶子。",
     ["cup"], "consistent", "只比杯子，瓶子不在问题范围"),
    ("画面中有几个人？", "画面中有一架无人机。依据：空中有四旋翼。",
     [], "consistent", "“无人机”不能被当成“没有人”"),
    ("画面中有几个人？", "画面中没有人，但有一个杯子。",
     ["person"], "conflict", "否定人 + YOLO 有 person"),
    ("画面中有几个人？", "画面中没有看到任何人。依据：逆光。",
     [], "consistent", "“没有看到任何人”"),
    ("画面中有瓶子吗？", "画面中没有水瓶。依据：桌面只有杯子。",
     [], "consistent", "别名“水瓶”的否定"),
    ("画面中有几个人？", "画面中无人。依据：讲台区域为空。",
     [], "consistent", "“无人”否定"),
    ("画面中有几个人？", "画面中无人员。依据：讲台区域为空。",
     [], "consistent", "“无人员”否定"),
    ("画面中有几个人？", "画面中未见到人。依据：讲台区域为空。",
     [], "consistent", "“未见到人”否定"),
    ("画面中有几个人？", "画面中看不到人。依据：逆光，只能看到轮廓。",
     ["person"], "conflict", "“看不到人” + YOLO 有"),
    ("画面中有几个人？", "画面中没有任何人。依据：讲台区域为空。",
     [], "consistent", "“没有任何人”"),
    ("画面中有灭火器吗？", "画面中没有灭火器，也没有人。",
     ["person"], "consistent", "只比灭火器；人不在问题范围"),
]


def _selftest():
    failed = 0
    for i, (q, a, y, expected, note) in enumerate(SELFTEST_CASES, 1):
        got = cross_check(q, a, y)
        ok = got == expected
        failed += 0 if ok else 1
        print(f"[{i:02d}] {'PASS' if ok else 'FAIL'}  {note}")
        print(f"     q={q!r}  yolo={y}  -> {got}（期望 {expected}）")
        if not ok:
            print("     detail=" + json.dumps(
                cross_check_detail(q, a, y), ensure_ascii=False))
    print(f"\n{len(SELFTEST_CASES) - failed}/{len(SELFTEST_CASES)} PASS")
    return failed


def main():
    ap = argparse.ArgumentParser(description="第9课 cross_check 三态判定")
    ap.add_argument("--question", help="问题原文")
    ap.add_argument("--answer", help="VLM 回答原文")
    ap.add_argument("--yolo", default="", help="同帧 YOLO 标签，逗号分隔")
    ap.add_argument("--selftest", action="store_true", help="跑离线断言")
    ap.add_argument("--json", action="store_true", help="输出完整 detail JSON")
    a = ap.parse_args()

    if a.selftest:
        sys.exit(1 if _selftest() else 0)
    if not a.question or a.answer is None:
        ap.error("需要 --question 与 --answer（或用 --selftest）")
    labels = [x.strip() for x in a.yolo.replace("，", ",").split(",") if x.strip()]
    detail = cross_check_detail(a.question, a.answer, labels)
    if a.json:
        print(json.dumps(detail, ensure_ascii=False, indent=2))
    else:
        print(detail["consistent"])
        print(detail["reason"])


if __name__ == "__main__":
    main()
