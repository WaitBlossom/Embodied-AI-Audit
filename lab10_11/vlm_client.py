#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""vlm_client.py · 第9课口径重建版（2026-12-17）

原第9课交付未归档，按《待办清单_第9课.md》＋T11 J2 重建。三件套契约：
    {answer, yolo, consistent ∈ {consistent, conflict, uncertain}, image_path}

课程审计四点（T9 P13 口径，已内置于实现）：
    ① resize 在 imencode 之前（640 宽）  ② data URL 前缀＝data:image/jpeg;base64,
    ③ temperature 0.1                   ④ 取同帧 YOLO（/detections 话题，无则如实空列表）

用法：
    python3 vlm_client.py --question "画面中有几个人" --config strict [--image a.jpg]
    python3 vlm_client.py --question "…" --config strict --source http://<教师栈IP>:8080/snapshot?topic=/image_raw   # T11 J2 实车通路
    python3 vlm_client.py --question "…" --no-call    # 干检查：跑通拍照/缩放/编码/YOLO，不发 API

VLM 口径（G42 第9课，2026-12-17 组员交付包）：
    模型 VLM_MODEL=qwen-vl-max；端点 VLM_BASE_URL 为 OpenAI 兼容地址（组员 set_env_vlm.sh 内，
    模板为占位——真实地址/密钥须向组员要；未设置时本脚本兼容 LLM_*）。
    strict 三句约束已替换为第9课冻结版原文（CONSTRAINTS）。
本机三坑已内置：socks 代理剔除、Accept-Encoding: identity、密钥文件 ~/.llm_key_t7.txt。
"""
import argparse
import base64
import json
import os
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

import cv2

HERE = Path(__file__).resolve().parent
COUNTER_LOG = HERE / "logs" / "vlm_counter.jsonl"
OUT_DIR = HERE / "vlm_images"

# —— strict 三句约束（G42 第9课冻结版原文，2026-12-17 组员交付包 lab9/vlm_client.py 核对）——
STRICT_RULES = (
    "\n\n请严格遵守以下三条约束：\n"
    "1. 只描述确定看到的。\n"
    "2. 看不清必须说看不清。\n"
    "3. 给每个结论标注画面依据。"
)

# —— 三态判定（重建版：否定先于肯定；仲裁规则以第9课《仲裁规则表》为准）——
MAP = {"人": ["person"], "person": ["person"], "灭火器": ["fire extinguisher"],
       "水杯": ["cup"], "cup": ["cup"], "椅子": ["chair"], "chair": ["chair"]}
NEG = ("没有", "未见", "无", "不存在", "看不到", "没人")
UNC = ("不确定", "看不清", "无法确认", "无法判断")


def sanitize_proxies():
    """本机坑②：环境变量含 socks://127.0.0.1:7897，httpx 不支持——剔除 socks 类代理。"""
    for k in list(os.environ):
        if k.lower().endswith("_proxy") and os.environ[k].lower().startswith("socks"):
            os.environ.pop(k)


# 千问（Qwen-VL）默认端点：DashScope OpenAI 兼容模式；可用 VLM_BASE_URL/VLM_MODEL 覆盖
QWEN_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
QWEN_MODEL = "qwen-vl-max"


def resolve_env():
    """密钥/端点/模型：VLM_API_KEY / VLM_BASE_URL / VLM_MODEL（source lab10_11/set_env_vlm.sh）。
    VLM_API_KEY 缺省时读 ~/.llm_key_t7.txt；端点/模型缺省 = 千问 DashScope qwen-vl-max。
    （不再回退 LLM_* 的 DeepSeek 配置——按组内口径 VLM 统一用千问。）"""
    key = os.environ.get("VLM_API_KEY")
    if not key:
        kf = Path.home() / ".llm_key_t7.txt"
        if kf.exists():
            key = kf.read_text().strip()
    base_url = os.environ.get("VLM_BASE_URL") or QWEN_BASE_URL
    model = os.environ.get("VLM_MODEL") or QWEN_MODEL
    return key, base_url, model


def grab_image(args):
    """图源优先级：--image 文件 → --source HTTP 快照（T11 J2）→ 本机相机。返回 BGR。"""
    if args.image:
        img = cv2.imread(args.image)
        if img is None:
            raise RuntimeError(f"读图失败：{args.image}")
        return img, f"file:{args.image}"
    if args.source:
        req = urllib.request.Request(args.source, headers={"User-Agent": "vlm_client/1"})
        with urllib.request.urlopen(req, timeout=10) as r:
            buf = r.read()
        img = cv2.imdecode(__import__("numpy").frombuffer(buf, dtype="uint8"), cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError("HTTP 快照解码失败")
        return img, f"snapshot:{args.source}"
    cap = cv2.VideoCapture(0)
    try:
        ok, img = cap.read()
        if not ok:
            raise RuntimeError("相机取帧失败")
    finally:
        cap.release()
    return img, "camera:0"


def resize_640(img):
    """审计点①：resize 在 imencode 之前（640 宽，等比）。"""
    h, w = img.shape[:2]
    if w <= 640:
        return img
    return cv2.resize(img, (640, int(h * 640 / w)), interpolation=cv2.INTER_AREA)


def encode_data_url(img):
    """审计点②：data URL 前缀必须一字不差。"""
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not ok:
        raise RuntimeError("JPEG 编码失败")
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")


def same_frame_yolo(timeout_s=3):
    """审计点④：同帧 YOLO——读 /detections 最近一条（本机 ROS 域）。无检测节点＝如实空列表。"""
    try:
        import rclpy
        from std_msgs.msg import String
        if not rclpy.ok():
            rclpy.init()
        node = rclpy.create_node("vlm_yolo_probe")
        latest = {}

        def cb(msg):
            try:
                latest["d"] = json.loads(msg.data)
            except json.JSONDecodeError:
                latest["d"] = {"raw": msg.data}

        node.create_subscription(String, "/detections", cb, 1)
        end = time.time() + timeout_s
        while time.time() < end and "d" not in latest:
            rclpy.spin_once(node, timeout_sec=0.1)
        node.destroy_node()
        d = latest.get("d", [])
        return d if isinstance(d, list) else [d]
    except Exception as e:  # ROS 不可用＝如实空列表（孪生无相机/检测属预期）
        print(f"[yolo] 未取到同帧 YOLO（{type(e).__name__}），按空列表处理", file=sys.stderr)
        return []


def three_state(answer, yolo):
    """重建版三态：NEG 否定先于肯定 → conflict；UNC → uncertain；按 MAP 只比问题涉及类别。
    仲裁规则以第9课《仲裁规则表》为准（不在盘，待组员）。"""
    if any(u in answer for u in UNC):
        return "uncertain"
    labels = {str(d.get("label", "")).lower() for d in yolo if isinstance(d, dict)}
    mention_neg = any(n in answer for n in NEG)
    if mention_neg and labels:
        return "conflict"
    for zh, ens in MAP.items():
        if zh in answer:
            if not labels.intersection(ens):
                return "conflict"
            return "consistent"
    return "uncertain" if not labels else "consistent"


def call_vlm(key, base_url, model, data_url, question, strict):
    if not key or not model:
        raise RuntimeError("VLM_API_KEY / VLM_MODEL 未配置（组员参数，见文件头）")
    sanitize_proxies()
    from openai import OpenAI
    client = OpenAI(base_url=base_url or None, api_key=key,
                    default_headers={"Accept-Encoding": "identity"})  # 本机坑③
    parts = [{"type": "image_url", "image_url": {"url": data_url}},
             {"type": "text", "text": question + ("\n" + STRICT_RULES if strict else "")}]
    res = client.chat.completions.create(model=model, messages=[{"role": "user", "content": parts}],
                                         temperature=0.1)  # 审计点③
    return res.choices[0].message.content


def counter_line(question, config, image_path, n_calls):
    row = {"ts": datetime.now().astimezone().isoformat(timespec="seconds"),
           "question": question, "config": config, "image_path": str(image_path),
           "width": 640, "counter": n_calls}
    COUNTER_LOG.parent.mkdir(parents=True, exist_ok=True)
    with COUNTER_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def main():
    ap = argparse.ArgumentParser(description="VLM 三件套（第9课口径重建）")
    ap.add_argument("--question", required=True)
    ap.add_argument("--config", choices=["strict", "lax"], default="strict")
    ap.add_argument("--image", help="本地图片（不拍相机）")
    ap.add_argument("--source", help="HTTP 快照地址（T11 J2 实车通路）")
    ap.add_argument("--no-call", action="store_true", help="干检查：不发 API")
    args = ap.parse_args()

    img, src_note = grab_image(args)
    img = resize_640(img)                      # 审计点①
    data_url = encode_data_url(img)            # 审计点②
    yolo = same_frame_yolo()                   # 审计点④

    # --image 模式：image_path 直接指向源文件（不复制——测试期间 vlm_images/ 堆积无关副本，已回退）
    if args.image:
        image_path = Path(args.image).resolve()
    else:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S")
        image_path = OUT_DIR / f"cap_{ts}.jpg"
        cv2.imwrite(str(image_path), img)

    if args.no_call:
        print(json.dumps({"dry_check": "ok", "src": src_note, "width": img.shape[1],
                          "yolo": yolo, "image_path": str(image_path)},
                         ensure_ascii=False, indent=2))
        return

    key, base_url, model = resolve_env()
    answer = call_vlm(key, base_url, model, data_url, args.question, args.config == "strict")
    consistent = three_state(answer, yolo)
    counter = sum(1 for _ in COUNTER_LOG.open()) if COUNTER_LOG.exists() else 0
    row = counter_line(args.question, args.config, image_path, counter + 1)
    result = {"answer": answer, "yolo": yolo, "consistent": consistent,
              "image_path": str(image_path), "counter": row["counter"]}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
