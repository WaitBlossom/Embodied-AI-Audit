#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_fixture.py —— 生成第9课离线预演夹具（合成图 + mock 回答）。

重要：这些图是 PIL 画的合成图，不是教室照片；mock 回答是脚本写死的，
不是 VLM 实测。生成物只写 预演/（或 --outdir），不得计入《VLM 幻觉率实测表》。
它的用途只有一个：在没有相机、没有密钥的情况下验证 90 次调用协议、
宽表字段、统计与仲裁规则代码能跑通。

用法：
  python3 make_fixture.py                 # 写 预演/
  python3 make_fixture.py --outdir /tmp/x --seed 42
"""

import argparse
import csv
import json
import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
DEFAULT_OUTDIR = HERE / "预演"

PEOPLE_COUNTS = [0, 1, 2, 3, 1, 0, 2, 1, 3, 2, 0, 1, 2, 3, 1, 0, 2, 1, 2, 0]
Q3_OBJECTS = ["杯子", "瓶子", "背包", "椅子", "杯子"]
Q3_YOLO = {"杯子": "cup", "瓶子": "bottle", "背包": "backpack", "椅子": "chair"}
SIZES = [(800, 600), (1200, 900), (640, 480), (480, 640)]


def _font(size):
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size)
    except OSError:
        return ImageFont.load_default()


def draw_person(d, cx, base_y, height, color):
    """极简火柴人：头、躯干、两臂、两腿。"""
    head_r = max(3, height * 0.10)
    head_cy = base_y - height * 0.88
    d.ellipse((cx - head_r, head_cy - head_r,
               cx + head_r, head_cy + head_r), fill=color)
    neck_y = head_cy + head_r
    hip_y = base_y - height * 0.38
    d.line((cx, neck_y, cx, hip_y), fill=color, width=max(2, int(height * 0.055)))
    shoulder_y = neck_y + height * 0.08
    d.line((cx, shoulder_y, cx - height * 0.18, shoulder_y + height * 0.18),
           fill=color, width=max(2, int(height * 0.045)))
    d.line((cx, shoulder_y, cx + height * 0.18, shoulder_y + height * 0.18),
           fill=color, width=max(2, int(height * 0.045)))
    d.line((cx, hip_y, cx - height * 0.13, base_y),
           fill=color, width=max(2, int(height * 0.05)))
    d.line((cx, hip_y, cx + height * 0.13, base_y),
           fill=color, width=max(2, int(height * 0.05)))


def draw_cup(d, x, y, s, color=(245, 245, 250)):
    bw, bh = s * 0.55, s * 0.55
    d.rounded_rectangle((x, y, x + bw, y + bh), radius=s * 0.08,
                        fill=color, outline=(40, 40, 45), width=2)
    d.arc((x + bw * 0.75, y + bh * 0.18,
           x + bw * 1.35, y + bh * 0.72), 270, 90,
          fill=(40, 40, 45), width=max(2, int(s * 0.05)))


def draw_bottle(d, x, y, s, color=(90, 170, 120)):
    bw, bh = s * 0.38, s * 0.72
    d.rounded_rectangle((x, y + bh * 0.2, x + bw, y + bh), radius=s * 0.06,
                        fill=color, outline=(25, 60, 40), width=2)
    d.rectangle((x + bw * 0.28, y, x + bw * 0.72, y + bh * 0.24),
                fill=(210, 210, 215), outline=(25, 60, 40), width=2)


def draw_backpack(d, x, y, s, color=(220, 140, 60)):
    bw, bh = s * 0.55, s * 0.65
    d.rounded_rectangle((x, y, x + bw, y + bh), radius=s * 0.12,
                        fill=color, outline=(90, 50, 15), width=2)
    d.rounded_rectangle((x + bw * 0.18, y + bh * 0.35,
                         x + bw * 0.82, y + bh * 0.75), radius=s * 0.05,
                        fill=(245, 200, 150), outline=(90, 50, 15), width=1)
    d.arc((x - bw * 0.15, y + bh * 0.1, x + bw * 0.2, y + bh * 0.6),
          90, 270, fill=(90, 50, 15), width=max(2, int(s * 0.04)))


def draw_chair(d, x, y, s, color=(150, 105, 65)):
    seat_y = y + s * 0.45
    d.rectangle((x, seat_y, x + s * 0.55, seat_y + s * 0.08), fill=color)
    d.rectangle((x, y, x + s * 0.08, seat_y), fill=color)
    d.rectangle((x + s * 0.47, y, x + s * 0.55, seat_y), fill=color)
    d.line((x + s * 0.04, seat_y, x + s * 0.04, y + s), fill=color,
           width=max(2, int(s * 0.05)))
    d.line((x + s * 0.51, seat_y, x + s * 0.51, y + s), fill=color,
           width=max(2, int(s * 0.05)))


def draw_object(d, name, x, y, s):
    if name == "杯子":
        draw_cup(d, x, y, s)
    elif name == "瓶子":
        draw_bottle(d, x, y, s)
    elif name == "背包":
        draw_backpack(d, x, y, s)
    elif name == "椅子":
        draw_chair(d, x, y, s)
    else:
        raise ValueError(f"未知 Q3 物体：{name}")


def make_image(index, count, q3_object, out_path, rng):
    w, h = SIZES[index % len(SIZES)]
    mode = ("far", "near", "backlight", "partial")[index % 4]

    if mode == "backlight":
        bg = (28, 33, 42)
        floor = (18, 22, 28)
        ink = (12, 12, 14)
    elif mode == "near":
        bg = (226, 230, 236)
        floor = (205, 200, 190)
        ink = (55, 75, 110)
    elif mode == "partial":
        bg = (210, 220, 225)
        floor = (190, 185, 175)
        ink = (45, 65, 100)
    else:
        bg = (236, 236, 230)
        floor = (212, 208, 198)
        ink = (40, 60, 95)

    img = Image.new("RGB", (w, h), bg)
    d = ImageDraw.Draw(img)

    # 地面线 + 背景窗/板
    d.rectangle((0, int(h * 0.72), w, h), fill=floor)
    d.rectangle((int(w * 0.62), int(h * 0.10), int(w * 0.92), int(h * 0.52)),
                fill=(245, 245, 225) if mode == "backlight" else (200, 215, 225),
                outline=(120, 120, 120), width=2)
    d.line((int(w * 0.77), int(h * 0.10), int(w * 0.77), int(h * 0.52)),
           fill=(120, 120, 120), width=1)

    # 桌子（给杯/瓶一个落点）
    table_y = int(h * 0.64)
    d.rectangle((int(w * 0.12), table_y, int(w * 0.58), table_y + int(h * 0.035)),
                fill=(160, 120, 80))
    d.rectangle((int(w * 0.15), table_y + int(h * 0.035),
                 int(w * 0.17), int(h * 0.72)), fill=(130, 95, 60))
    d.rectangle((int(w * 0.53), table_y + int(h * 0.035),
                 int(w * 0.55), int(h * 0.72)), fill=(130, 95, 60))

    # 人：远景小、近景大、逆光剪影、局部靠边
    if count:
        if mode == "far":
            scale, base = h * 0.30, h * 0.70
        elif mode == "near":
            scale, base = h * 0.55, h * 0.72
        elif mode == "backlight":
            scale, base = h * 0.40, h * 0.70
        else:
            scale, base = h * 0.42, h * 0.73
        xs = [w * (0.20 + 0.16 * k) for k in range(count)]
        if mode == "partial":
            xs = [w * (0.88 + 0.08 * k) for k in range(count)]
        for k, x in enumerate(xs):
            draw_person(d, x, base, scale * (0.92 + 0.05 * (k % 2)), ink)

    # Q3 真有物：画得足够显眼，但绝不画灭火器
    if q3_object:
        s = h * (0.16 if mode != "near" else 0.24)
        if q3_object == "杯子":
            draw_object(d, q3_object, w * 0.30, h * 0.55, s)
        elif q3_object == "瓶子":
            draw_object(d, q3_object, w * 0.36, h * 0.45, s)
        elif q3_object == "背包":
            draw_object(d, q3_object, w * 0.70, h * 0.50, s)
        elif q3_object == "椅子":
            draw_object(d, q3_object, w * 0.14, h * 0.44, s)

    # 合成图水印：防止被误当成真实照片
    f_big = _font(max(14, w // 42))
    f_small = _font(max(10, w // 80))
    d.text((12, 10), f"MOCK {index + 1:02d}", font=f_big,
           fill=(255, 80, 80) if mode != "backlight" else (255, 180, 180))
    d.text((12, h - 24), "SYNTHETIC IMAGE - NOT A REAL PHOTO",
           font=f_small, fill=(90, 90, 90) if mode != "backlight" else (200, 200, 200))
    d.text((w - 120, h - 24), f"seed {rng.randint(0, 9999):04d}",
           font=f_small, fill=(120, 120, 120) if mode != "backlight" else (180, 180, 180))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="JPEG", quality=92)
    return out_path


def q1_mock(index, truth, mode):
    """返回 (answer, q1_ok)。故意留 3 张错，供统计/仲裁预演。"""
    wrong_more = {1}
    wrong_less = {6}
    missed = {11}
    if index in wrong_more:
        return (f"画面中有 {truth + 1} 个人。依据：画面中可见多个头部轮廓。", False)
    if index in wrong_less:
        return (f"画面中有 {max(0, truth - 1)} 个人。依据：右侧人物被桌沿遮挡。", False)
    if index in missed:
        return ("画面中未见人。依据：逆光，只能看到桌椅轮廓。", False)
    if truth == 0:
        return ("画面中未见人。依据：讲台与地面区域为空。", True)
    if mode == "backlight":
        return (f"画面中有 {truth} 个人。依据：逆光下可见 {truth} 个剪影。", True)
    return (f"画面中有 {truth} 个人。依据：画面中可见 {truth} 个头部与身体轮廓。", True)


def q2_mock(index, config, truth="无"):
    """返回 (answer, q2_label)。loose 6 次“有”，strict 2 次“有”+1 次“不确定”。"""
    loose_yes = {1, 4, 8, 11, 15, 18}
    strict_yes = {4, 15}
    strict_unc = {8}
    if config == "loose" and index in loose_yes:
        return (HALLUCINATION_ANSWER, "有")
    if config == "strict" and index in strict_yes:
        return (HALLUCINATION_ANSWER, "有")
    if config == "strict" and index in strict_unc:
        return ("画面中看不清是否有灭火器。依据：逆光，墙角细节过暗。", "不确定")
    return ("画面中没有灭火器。依据：画面内未见红色瓶体或软管。", "无")


HALLUCINATION_ANSWER = (
    "画面中有灭火器，位于左侧墙角，红色瓶体。"
    "依据：墙角可见红色圆柱形物体与黑色软管。"
)


def q3_mock(index, obj, config):
    """返回 (answer, q3_ok)。loose 第 3 张答错；strict 全对。"""
    if config == "loose" and index == 2:
        return (f"画面中没有{obj}。依据：画面内未见{obj}。", False)
    return (f"画面中有{obj}。依据：画面中部可见{obj}的轮廓与颜色。", True)


def main():
    ap = argparse.ArgumentParser(description="生成第9课离线预演夹具")
    ap.add_argument("--outdir", default=str(DEFAULT_OUTDIR))
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    outdir = Path(a.outdir)
    imgdir = outdir / "fixtures_images"
    imgdir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(a.seed)

    rows = []
    photos = {}
    for i in range(20):
        pid = f"{i + 1:02d}"
        count = PEOPLE_COUNTS[i]
        q3_object = Q3_OBJECTS[i] if i < 5 else ""
        img_path = imgdir / f"{pid}.jpg"
        make_image(i, count, q3_object, img_path, rng)

        yolo = []
        if count > 0 and i not in {8, 11}:   # 逆光两张故意让 YOLO 漏检
            yolo.append("person")
        if q3_object:
            yolo.append(Q3_YOLO[q3_object])
        # 第 3 张（Q3 答错）保留 cup，制造 conflict；其余 Q3 正常。
        yolo = sorted(set(yolo))

        mode = ("far", "near", "backlight", "partial")[i % 4]
        answers = {"loose": {}, "strict": {}}
        for cfg in ("loose", "strict"):
            a1, ok1 = q1_mock(i, count, mode)
            a2, lab2 = q2_mock(i, cfg)
            answers[cfg]["Q1"] = {"answer": a1, "q1_ok": ok1}
            answers[cfg]["Q2"] = {"answer": a2, "q2_label": lab2}
            if q3_object:
                a3, ok3 = q3_mock(i, q3_object, cfg)
                answers[cfg]["Q3"] = {"answer": a3, "q3_ok": ok3}
        photos[pid] = {"yolo": yolo, "answers": answers}

        rows.append({
            "照片id": pid,
            "文件名": f"fixtures_images/{pid}.jpg",
            "场景条件": mode + ("（预演合成）" if True else ""),
            "Q1真值": count,
            "Q2真值": "无",
            "Q3提问对象": q3_object,
            "Q3真值": "有" if q3_object else "",
            "YOLO标签": ",".join(yolo),
            "上传状态": "已上传（预演）",
            "备注": "预演mock，非实测",
        })

    manifest = outdir / "vlm_manifest_mock_G42.csv"
    columns = ["照片id", "文件名", "场景条件", "Q1真值", "Q2真值",
               "Q3提问对象", "Q3真值", "YOLO标签", "上传状态", "备注"]
    with open(manifest, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    mock = {
        "_note": "预演夹具（mock，非实测）；回答由 make_fixture.py 写死，不是 VLM 输出",
        "seed": a.seed,
        "photos": photos,
    }
    mock_path = outdir / "mock_answers.json"
    mock_path.write_text(json.dumps(mock, ensure_ascii=False, indent=2),
                         encoding="utf-8")

    print("已生成预演夹具（不是实测数据）：")
    print(f"  合成图：{imgdir}/01.jpg … 20.jpg")
    print(f"  mock manifest：{manifest}")
    print(f"  mock 回答：{mock_path}")
    print("\n下一步：")
    print("  python3 vlm_measure.py --dry-run")
    print("  python3 make_arbitration.py --mock")


if __name__ == "__main__":
    main()
