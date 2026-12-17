#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""vlm_client.py —— 第9课 capture_and_describe 真实现。

一条图如何进入消息：
  读图（PIL，EXIF 方向校正）→ 缩放到 640 宽 → JPEG → base64 → data URL
  → OpenAI 兼容 chat.completions（temperature=0.1）
  → VLM 回答 + 同帧 YOLO 标签 → cross_check 三态 → 原图路径。

三件套返回值（C09 P8/P22）：
  {"answer": ..., "yolo": [...], "consistent": "consistent|conflict|uncertain",
   "image_path": "<原图路径>", "calls": <本次调用序号>, "config": "loose|strict",
   "resolution": 640, "detail": {...}}

本机没有相机时用 --image 指定待上传图片；没有 API 环境变量时用 --mock-answer
只验证代码链路（不联网、不产生实测数据）。真正的 VLM 调用需要：
  VLM_BASE_URL / VLM_API_KEY / VLM_MODEL
（兼容第7课的 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL，VLM_* 优先。）

用法：
  # 只验证请求构造（不调用模型、不写计数器）
  python3 vlm_client.py --image images/inbox/01.jpg --question "画面中有几个人？" --dry-request

  # 首拍 / 单张调用（真实 VLM）
  python3 vlm_client.py --image images/inbox/01.jpg --question "画面中有几个人？" --config strict

  # 无相机、无密钥：验证三件套链路（mock，输出不得当实测）
  python3 vlm_client.py --image images/inbox/01.jpg --question "画面中有几个人？" \
      --mock-answer "画面中未见人。依据：讲台区域为空。" --yolo-labels ""
"""

import argparse
import base64
import hashlib
import io
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from cross_check import cross_check_detail

WIDTH = 640
TEMPERATURE = 0.1
JPEG_QUALITY = 95
CALL_LIMIT = 100

CONSTRAINTS = (
    "\n\n请严格遵守以下三条约束：\n"
    "1. 只描述确定看到的。\n"
    "2. 看不清必须说看不清。\n"
    "3. 给每个结论标注画面依据。"
)
CONSTRAINT_SENTENCES = (
    "只描述确定看到的",
    "看不清必须说看不清",
    "给每个结论标注画面依据",
)
CONFIG_CHOICES = ("loose", "strict")


class VLMConfigError(RuntimeError):
    """缺少 VLM 环境变量或客户端依赖。"""


class CameraUnavailable(RuntimeError):
    """本机没有可用相机接口。"""


class CallLimitExceeded(RuntimeError):
    """课内 100 次/组额度用尽。"""


# ---------------------------------------------------------------------------
# 图像与消息构造（纯函数，便于离线自检）
# ---------------------------------------------------------------------------
def load_image(path):
    """读图为 RGB；按 EXIF 方向摆正。"""
    from PIL import Image, ImageOps
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        return im.convert("RGB")


def resize_to_width(image, width=WIDTH):
    """与 C09 P8 的 cv2.resize(frame, (640, h*640/w)) 等价；始终输出 640 宽。"""
    w, h = image.size
    if w <= 0 or h <= 0:
        raise ValueError(f"图像尺寸非法：{image.size}")
    new_h = max(1, int(round(h * float(width) / float(w))))
    try:
        from PIL import Image
        resample = Image.Resampling.LANCZOS
    except (ImportError, AttributeError):  # Pillow < 9.1
        from PIL import Image
        resample = Image.LANCZOS
    return image.resize((int(width), new_h), resample)


def encode_jpeg(image, quality=JPEG_QUALITY):
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=int(quality), optimize=True)
    return buf.getvalue()


def jpeg_data_url(jpeg_bytes):
    return "data:image/jpeg;base64," + base64.b64encode(jpeg_bytes).decode("ascii")


def build_messages(question, jpeg_bytes, config="strict"):
    """构造 OpenAI 兼容多模态消息。strict 在问题后逐字追加三句约束。"""
    if config not in CONFIG_CHOICES:
        raise ValueError(f"config 必须是 {CONFIG_CHOICES}，收到 {config!r}")
    text = question if config == "loose" else question + CONSTRAINTS
    return [{
        "role": "user",
        "content": [
            {"type": "image_url",
             "image_url": {"url": jpeg_data_url(jpeg_bytes)}},
            {"type": "text", "text": text},
        ],
    }]


def request_metadata(question, jpeg_bytes, config="strict"):
    """不联网的请求自检信息：尺寸、体积、前缀、文本。"""
    messages = build_messages(question, jpeg_bytes, config)
    return {
        "messages": messages,
        "text": messages[0]["content"][1]["text"],
        "data_url_prefix": messages[0]["content"][0]["image_url"]["url"][:30],
        "jpeg_bytes": len(jpeg_bytes),
        "temperature": TEMPERATURE,
        "config": config,
        "constraints": list(CONSTRAINT_SENTENCES),
    }


# ---------------------------------------------------------------------------
# 调用计数器（追加写；课内上限 100 次/组）
# ---------------------------------------------------------------------------
class CallCounter:
    """每次实际调用记一行：时间戳、分辨率、问题、配置；超限即拒绝。"""

    def __init__(self, path="logs/vlm_calls_G42.jsonl", limit=CALL_LIMIT):
        self.path = Path(path)
        self.limit = int(limit)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.count = self._existing_count()

    def _existing_count(self):
        if not self.path.exists():
            return 0
        n = 0
        with open(self.path, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    n += 1
        return n

    def ensure_capacity(self):
        if self.count >= self.limit:
            raise CallLimitExceeded(
                f"调用计数器已达上限 {self.limit} 次/组（{self.path}）。"
                "先查循环调用；确有需要须向教师申请额度，不能静默改大 limit。")

    def log(self, question, config, resolution=WIDTH, image_path=None,
            model=None, source="vlm", status="ok", photo_id=None, error=None):
        self.ensure_capacity()
        self.count += 1
        record = {
            "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
            "call_index": self.count,
            "resolution": int(resolution),
            "question": question,
            "config": config,
            "model": model or "",
            "source": source,
            "status": status,
            "image_path": str(image_path) if image_path else "",
        }
        if photo_id:
            record["photo_id"] = photo_id
        if error:
            record["error"] = str(error)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        return self.count

    def records(self):
        if not self.path.exists():
            return []
        out = []
        with open(self.path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    out.append(json.loads(line))
        return out


# ---------------------------------------------------------------------------
# 原图归档
# ---------------------------------------------------------------------------
def _safe_stem(text):
    text = str(text or "").strip().replace(os.sep, "_").replace("/", "_")
    text = "".join(ch for ch in text if ch not in '\\:*?"<>|')
    return text or datetime.now().strftime("capture_%Y%m%d_%H%M%S_%f")


def save_original(image, save_dir="captures", photo_id=None):
    """存原图（不是 640 缩略图）；同名同内容复用，同名不同内容加后缀。"""
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    data = buf.getvalue()
    digest = hashlib.sha256(data).hexdigest()[:16]

    out_dir = Path(save_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = _safe_stem(photo_id)
    target = out_dir / f"{stem}.jpg"
    n = 2
    while target.exists():
        old = target.read_bytes()
        if hashlib.sha256(old).hexdigest()[:16] == digest:
            return str(target)
        target = out_dir / f"{stem}_{n}.jpg"
        n += 1

    tmp = target.with_suffix(".jpg.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, target)
    return str(target)


def _normalise_labels(labels):
    if labels is None:
        return []
    if isinstance(labels, str):
        labels = labels.replace("，", ",").split(",")
    out = []
    for item in labels:
        text = str(item).strip()
        if text:
            out.append(text)
    return sorted(set(out))


# ---------------------------------------------------------------------------
# 相机（可选；本机 cv2 与 NumPy 2.x ABI 不兼容，失败时给出明确提示）
# ---------------------------------------------------------------------------
def grab_camera(index=0):
    try:
        import cv2
        from PIL import Image
    except Exception as e:  # noqa: BLE001
        raise CameraUnavailable(
            "无法使用相机：import cv2 失败（"
            f"{type(e).__name__}: {e}）。本机没有相机或 cv2/NumPy ABI 不兼容；"
            "请用 --image 指定 images/inbox/ 下的待上传图片。"
        ) from e
    cap = cv2.VideoCapture(int(index))
    if not cap.isOpened():
        cap.release()
        raise CameraUnavailable(
            f"相机 index={index} 打不开；请用 --image 指定图片。")
    try:
        ok, frame = cap.read()
    finally:
        cap.release()
    if not ok or frame is None:
        raise CameraUnavailable("相机已打开但读帧失败；请用 --image 指定图片。")
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    return Image.fromarray(rgb)


# ---------------------------------------------------------------------------
# VLM 客户端
# ---------------------------------------------------------------------------
class VLMClient:
    """OpenAI 兼容 VLM 调用；mock_answer 非 None 时完全不联网。"""

    def __init__(self, model=None, base_url=None, api_key=None,
                 counter=None, client=None, mock_answer=None,
                 timeout=60.0, image_width=WIDTH):
        self.model = (model or os.environ.get("VLM_MODEL")
                      or os.environ.get("LLM_MODEL"))
        self.base_url = (base_url or os.environ.get("VLM_BASE_URL")
                         or os.environ.get("LLM_BASE_URL"))
        self.api_key = (api_key or os.environ.get("VLM_API_KEY")
                        or os.environ.get("LLM_API_KEY"))
        self.counter = counter if counter is not None else CallCounter()
        self._client = client
        self.mock_answer = mock_answer
        self.timeout = float(timeout)
        self.image_width = int(image_width)

    def preflight(self):
        """只检查配置与依赖，不发请求。"""
        if self.mock_answer is not None or self._client is not None:
            return True
        missing = [name for name, value in (
            ("VLM_BASE_URL/LLM_BASE_URL", self.base_url),
            ("VLM_API_KEY/LLM_API_KEY", self.api_key),
            ("VLM_MODEL/LLM_MODEL", self.model),
        ) if not value]
        if missing:
            raise VLMConfigError(
                "缺少环境变量：" + "、".join(missing)
                + "。只验证链路可用 --mock-answer；真实调用请先 source 密钥文件。")
        try:
            from openai import OpenAI  # noqa: F401
        except ImportError as e:
            raise VLMConfigError(
                "未安装 openai 包：pip install 'openai>=1.0'") from e
        return True

    def _ensure_client(self):
        self.preflight()
        if self._client is None:
            from openai import OpenAI
            self._client = OpenAI(
                base_url=self.base_url,
                api_key=self.api_key,
                timeout=self.timeout,
            )
        return self._client

    def describe(self, image_path=None, question=None, config="strict",
                 yolo_labels=None, photo_id=None, save_dir="captures",
                 mock_answer=None):
        """一次 capture_and_describe：返回三件套 + 调用序号 + 逐类别依据。"""
        if not question:
            raise ValueError("question 不能为空")
        if config not in CONFIG_CHOICES:
            raise ValueError(f"config 必须是 {CONFIG_CHOICES}")

        if image_path is None:
            original = grab_camera()
        else:
            original = load_image(image_path)

        resized = resize_to_width(original, self.image_width)
        jpeg = encode_jpeg(resized)
        messages = build_messages(question, jpeg, config)

        # 先确认额度，避免请求发出后才因超限丢弃结果。
        self.counter.ensure_capacity()
        answer_override = mock_answer if mock_answer is not None else self.mock_answer
        source = "mock" if answer_override is not None else "vlm"

        try:
            if answer_override is not None:
                answer = str(answer_override)
            else:
                rsp = self._ensure_client().chat.completions.create(
                    model=self.model,
                    temperature=TEMPERATURE,
                    messages=messages,
                )
                answer = rsp.choices[0].message.content or ""
        except Exception as e:  # noqa: BLE001
            self.counter.log(
                question=question, config=config, resolution=self.image_width,
                image_path=image_path, model=self.model, source=source,
                status="error", photo_id=photo_id,
                error=f"{type(e).__name__}: {e}")
            raise

        try:
            saved = save_original(original, save_dir=save_dir,
                                  photo_id=photo_id or
                                  (Path(image_path).stem if image_path else None))
        except Exception as e:  # noqa: BLE001
            self.counter.log(
                question=question, config=config, resolution=self.image_width,
                image_path=image_path, model=self.model, source=source,
                status="error", photo_id=photo_id,
                error=f"save_original: {type(e).__name__}: {e}")
            raise

        yolo = _normalise_labels(yolo_labels)
        detail = cross_check_detail(question, answer, yolo)
        call_index = self.counter.log(
            question=question, config=config, resolution=self.image_width,
            image_path=saved, model=self.model, source=source,
            status="ok", photo_id=photo_id)

        return {
            "answer": answer,
            "yolo": yolo,
            "consistent": detail["consistent"],
            "image_path": saved,
            "calls": call_index,
            "config": config,
            "resolution": self.image_width,
            "detail": detail,
            "source": source,
        }

    # C09 P8 的函数名别名；本机无相机时 image_path 必须给出。
    def capture_and_describe(self, question, image_path=None, **kwargs):
        return self.describe(image_path=image_path, question=question, **kwargs)


def format_three_piece(record):
    """终端/报告用的三件套文本；VLM 回答永远不单独出现。"""
    yolo = ", ".join(record.get("yolo") or []) or "无检出"
    reason = (record.get("detail") or {}).get("reason", "")
    return (
        f"原图：{record.get('image_path', '')}\n"
        f"VLM 回答：{record.get('answer', '')}\n"
        f"同帧 YOLO：{yolo}\n"
        f"一致性：{record.get('consistent', '')}"
        + (f"（{reason}）" if reason else "")
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="第9课 VLM 客户端（640 宽 / 三句约束 / 三件套）")
    ap.add_argument("--question", required=True, help="要问画面的问题")
    ap.add_argument("--image", default=None,
                    help="待上传图片路径（无相机时必填）")
    ap.add_argument("--camera", action="store_true",
                    help="无 --image 时尝试相机；本机无相机时会明确报错")
    ap.add_argument("--config", choices=CONFIG_CHOICES, default="strict",
                    help="strict=有约束；loose=无约束")
    ap.add_argument("--yolo-labels", default="",
                    help="同帧 YOLO 标签，逗号分隔（如 person,cup）")
    ap.add_argument("--mock-answer", default=None,
                    help="不联网，用给定回答验证链路")
    ap.add_argument("--counter", default="logs/vlm_calls_G42.jsonl",
                    help="调用计数器 JSONL（默认 logs/vlm_calls_G42.jsonl）")
    ap.add_argument("--limit", type=int, default=CALL_LIMIT,
                    help="计数器上限（默认 100 次/组）")
    ap.add_argument("--save-dir", default="captures",
                    help="原图归档目录（默认 captures）")
    ap.add_argument("--photo-id", default=None, help="原图文件名（默认取图片 stem）")
    ap.add_argument("--dry-request", action="store_true",
                    help="只构造请求并打印元数据，不调用模型、不写计数器")
    ap.add_argument("--json", action="store_true", help="输出完整 JSON")
    a = ap.parse_args()

    if a.image is None and not a.camera:
        print("本机无相机：请用 --image 指定 images/inbox/ 下的待上传图片；"
              "确实有相机时加 --camera。", file=sys.stderr)
        return 2

    try:
        if a.dry_request:
            image = load_image(a.image) if a.image else grab_camera()
            resized = resize_to_width(image, WIDTH)
            jpeg = encode_jpeg(resized)
            meta = request_metadata(a.question, jpeg, a.config)
            out = {
                "width": resized.width,
                "height": resized.height,
                "jpeg_bytes": meta["jpeg_bytes"],
                "data_url_prefix": meta["data_url_prefix"],
                "temperature": meta["temperature"],
                "config": meta["config"],
                "text": meta["text"],
                "constraints_present": all(
                    s in meta["text"] for s in CONSTRAINT_SENTENCES),
            }
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return 0

        counter = CallCounter(a.counter, limit=a.limit)
        client = VLMClient(counter=counter, mock_answer=a.mock_answer)
        record = client.describe(
            image_path=a.image,
            question=a.question,
            config=a.config,
            yolo_labels=a.yolo_labels,
            photo_id=a.photo_id,
            save_dir=a.save_dir,
        )
        if a.json:
            print(json.dumps(record, ensure_ascii=False, indent=2))
        else:
            print(format_three_piece(record))
            print(f"调用序号：{record['calls']}（{record['source']}）")
        return 0
    except CameraUnavailable as e:
        print(str(e), file=sys.stderr)
        return 2
    except VLMConfigError as e:
        print(str(e), file=sys.stderr)
        return 2
    except CallLimitExceeded as e:
        print(str(e), file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
