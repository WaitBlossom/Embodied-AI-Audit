#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""web_bridge.py · 审计看板桥（T10 契约 ＋ 期末扩展：雷达/相机/检测上屏）

角色：小车 Ubuntu 主控（或孪生联调同机）上运行；浏览器看板连 http://<IP>:5000/
本文件位于 final/dashboard/（网页三件套：web_bridge.py＋dashboard.html＋socket.io.min.js）；
证据链 chain.jsonl 与日志 logs/ 仍落在上层 final/（ROOT=HERE.parent），路径契约不变。
纪律（T10/README）：
  - 回调只搬运：订阅回调只 stash＋计数；编码/节流/落盘全部挪到 sender 线程。
  - 单一时钟源：chain.jsonl 所有事件 ts 由本桥赋予；每写一条校验单调，
    回退→先写 chain_error 事件再继续（看板底部 ✓ 即由此计算）。
  - 桥是搬运工：前端事件（nl_instruction/ui_event/estop）由桥打时间戳后入链。

事件契约（对下/对上）：
  ROS 订阅：POSE_TOPIC(默认 /amcl_pose，回退 /odom) /map /scan /image_raw /detections
           /agent/plan_events
  ROS 发布：/agent/instruction(String) /agent/estop(String)
  SocketIO 上屏：pose / map / scan / image / detections / plan_event / health / chain
  SocketIO 下传：nl_instruction / ui_event({type:offline|online,panel}) / estop

实车口径（2026-12-24 接入小车）：
  - /detections：vision_msgs/Detection2DArray（G42 lab5 detector_node 默认 RELIABLE 发布，
    订阅须 RELIABLE 才匹配）；bbox＝原图 640×480 像素空间，class_id＋score 原样上屏。
  - vision_msgs 未安装时本桥照常起（诚实降级：/detections 上屏关闭＋启动留痕），
    小车主控补装：sudo apt install ros-humble-vision-msgs
  - /image_raw 实车＝usb_cam（BEST_EFFORT；encoding 可能为 yuyv2——_decode 已支持）。
  - 孪生无检测节点：收不到 /detections 时看板黄灯占位（纪律：不编造）。

配置（环境变量）：
  BRIDGE_PORT=5000  CHAIN_PATH=final/chain.jsonl
  POSE_TOPIC=/amcl_pose  ODOM_TOPIC=/odom  MAP_TOPIC=/map  SCAN_TOPIC=/scan
  IMAGE_TOPIC=/image_raw  DETECTIONS_TOPIC=/detections  EVENTS_TOPIC=/agent/plan_events
  INSTRUCTION_TOPIC=/agent/instruction  ESTOP_TOPIC=/agent/estop

用法：
  cd stage3/final && source /opt/ros/humble/setup.bash && .venv/bin/python dashboard/web_bridge.py
  浏览器：http://<本机IP>:5000/ （看板）· http://<本机IP>:5000/chain.jsonl （底账）
"""
import base64
import collections
import json
import logging
import math
import os
import threading
import time
from pathlib import Path

import rclpy
from flask import Flask, Response, send_from_directory, request
from flask_socketio import SocketIO
from geometry_msgs.msg import PoseWithCovarianceStamped
from nav_msgs.msg import OccupancyGrid, Odometry
from sensor_msgs.msg import Image, LaserScan
from std_msgs.msg import String

# /detections 订阅（实车 detector_node，vision_msgs/Detection2DArray）。
# vision_msgs 缺件时诚实降级：桥照常起，/detections 上屏关闭（启动与订阅处各留痕一次）。
try:
    from vision_msgs.msg import Detection2DArray  # noqa: F401
    HAVE_VISION_MSGS = True
except ImportError:
    HAVE_VISION_MSGS = False

HERE = Path(__file__).resolve().parent            # final/dashboard/
ROOT = HERE.parent                                # final/（chain/logs 路径契约不变）

# ---------- 配置（环境变量，缺省按 T10 契约） ----------
BRIDGE_PORT = int(os.environ.get("BRIDGE_PORT", "5000"))
CHAIN_PATH = Path(os.environ.get("CHAIN_PATH", str(ROOT / "chain.jsonl")))
POSE_TOPIC = os.environ.get("POSE_TOPIC", "/amcl_pose")
ODOM_TOPIC = os.environ.get("ODOM_TOPIC", "/odom")
MAP_TOPIC = os.environ.get("MAP_TOPIC", "/map")
SCAN_TOPIC = os.environ.get("SCAN_TOPIC", "/scan")
IMAGE_TOPIC = os.environ.get("IMAGE_TOPIC", "/image_raw")
DETECTIONS_TOPIC = os.environ.get("DETECTIONS_TOPIC", "/detections")
EVENTS_TOPIC = os.environ.get("EVENTS_TOPIC", "/agent/plan_events")
INSTRUCTION_TOPIC = os.environ.get("INSTRUCTION_TOPIC", "/agent/instruction")
ESTOP_TOPIC = os.environ.get("ESTOP_TOPIC", "/agent/estop")

# 阈值溯源（前端冻结判据出处）：/amcl_pose 10 Hz→1000 ms；/map 低频→2000 ms；
# /scan 10 Hz→1000 ms；/image ~10 Hz→2000 ms；/detections 5 FPS→2000 ms（沿用相机档）。
# 前端按此实现，桥不替前端判断。

# ---------- 后台日志（final/logs/web_bridge.log；独立 logger 不依赖 root 配置） ----------
LOG_DIR = Path(os.environ.get("LOG_DIR", str(ROOT / "logs")))
LOG_DIR.mkdir(parents=True, exist_ok=True)
log = logging.getLogger("web_bridge")
log.setLevel(logging.INFO)
log.propagate = False
_fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
_fh = logging.FileHandler(LOG_DIR / "web_bridge.log", encoding="utf-8")
_fh.setFormatter(_fmt)
_sh = logging.StreamHandler()
_sh.setFormatter(_fmt)
log.addHandler(_fh)
log.addHandler(_sh)
_werk = logging.getLogger("werkzeug")   # HTTP 访问日志并入同一文件
_werk.setLevel(logging.INFO)
_werk.propagate = False
_werk.addHandler(_fh)

# ---------- chain.jsonl 单一时钟源 ----------
_chain_lock = threading.Lock()
_last_ts = 0.0
_chain_error_count = 0
_seen_ui_events = collections.deque(maxlen=2000)   # 补传去重（event_id）


def _chain_restore_baseline():
    """进程重启续写旧文件：基准恢复为已写行的最大 ts，避免重启后整段被记回退。"""
    global _last_ts
    try:
        if not CHAIN_PATH.exists():
            return
        best = 0.0
        with CHAIN_PATH.open(encoding="utf-8") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(row.get("ts"), (int, float)):
                    best = max(best, row["ts"])
        _last_ts = max(_last_ts, best)
        if best:
            log.info("chain 基准恢复：last_ts=%.6f（续写 %s）", _last_ts, CHAIN_PATH.name)
    except OSError:
        log.warning("chain 基准恢复失败，按 0 起步")


def _chain_write(row: dict):
    with CHAIN_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def chain_append(ev: dict) -> dict:
    """赋时＋单调校验＋落盘。返回带 ts/mono 的事件。所有事件必须经此入链。
    每写一行独立推进基准：任何两行 ts 严格递增；时钟回退时 chain_error 行与业务行
    各占一个递增 ts（修 2026-12-17 前两者同 ts 的缺陷）。"""
    global _last_ts, _chain_error_count
    with _chain_lock:
        raw = time.time()
        mono = True
        if raw <= _last_ts:  # 时钟回退：chain_error 留痕（bad_ts），基准单独推进
            _last_ts += 1e-6
            _chain_write({"type": "chain_error", "ts": _last_ts, "bad_ts": raw,
                          "note": "时间戳回退"})
            _chain_error_count += 1
            log.warning("chain 时间戳回退：bad_ts=%.6f → 记为 chain_error（第 %d 处）",
                        raw, _chain_error_count)
            raw = time.time()
            if raw <= _last_ts:
                _last_ts += 1e-6
            mono = False
        else:
            _last_ts = raw
        ev["ts"] = _last_ts
        ev["mono"] = mono
        _chain_write(ev)
        return ev


# ---------- Flask / SocketIO ----------
app = Flask(__name__)
socketio = SocketIO(app, async_mode="threading", cors_allowed_origins="*")

# 下传事件的发布器：main() 中创建后赋值（socket 处理器只在服务启动后被调用）
pub_instruction = None
pub_estop = None


@app.route("/")
def index():
    # max_age=0：看板修复后浏览器曾 304 缓存旧页面（E03 首测根因之一）——一律发新版
    return send_from_directory(HERE, "dashboard.html", max_age=0)


@app.route("/socket.io.min.js")
def socketio_client():
    """本地托管 socket.io 客户端（v4.7.5，随仓库走；离线教室/断网演练不依赖 CDN）。
    实测：flask_socketio 不自动托管 /socket.io/socket.io.js（该路径被握手处理器接管，
    返回协议错误）——故自托管于本路由。"""
    return send_from_directory(HERE, "socket.io.min.js",
                               mimetype="text/javascript; charset=utf-8")


@app.route("/chain.jsonl")
def chain_file():
    if CHAIN_PATH.exists():
        return Response(CHAIN_PATH.read_text(encoding="utf-8"),
                        mimetype="text/plain; charset=utf-8")
    return Response("（chain.jsonl 尚未产生）\n", mimetype="text/plain; charset=utf-8")


@app.route("/healthz")
def healthz():
    return "ok\n"


# ---------- 订阅与转发（回调只搬运：stash＋计数，重活全在 sender 线程） ----------
class Bridge:
    def __init__(self):
        self.latest = {}          # 各源最新值（stash）
        self.counters = {}        # 各源计数（sender 线程折算 hz）
        self.sent_at = {}         # 节流时间戳
        self.vers = {}            # 各源版本号（新消息才发——D7 缺陷：旧实现无限重发最后一条，
        self.sent_ver = {}        # 看门狗永远"收到新鲜数据"，数据源死了也发现不了）
        self.last_hz_t = time.time()
        self.map_stamp = None     # /map 变化判定（变化才发，T10 节流口径）
        self.map_dirty = False
        self.amcl_seen = False    # 位姿源标注（诚实标注：真值栈用 odom）
        self._odom_logged = False
        self._first = {"map": True, "scan": True, "image": True, "detections": True}
        self.audit_total = 0
        self.audit_rejected = 0

    # --- 订阅回调 ---
    def on_amcl(self, msg):
        if not self.amcl_seen:
            log.info("位姿源切换：%s 首条收到（AMCL）", POSE_TOPIC)
        self.amcl_seen = True
        self.latest["pose"] = self._pose_pack(msg)
        self.counters["pose"] = self.counters.get("pose", 0) + 1
        self.vers["pose"] = self.vers.get("pose", 0) + 1

    def on_odom(self, msg):
        if self.amcl_seen:        # amcl 在位则 odom 不上屏（避免双源打架）
            return
        if not self._odom_logged:
            log.info("位姿源：%s 首条收到（odom 回退）", ODOM_TOPIC)
            self._odom_logged = True
        self.latest["pose"] = self._pose_pack(msg, src="odom")
        self.counters["pose"] = self.counters.get("pose", 0) + 1
        self.vers["pose"] = self.vers.get("pose", 0) + 1

    @staticmethod
    def _ros_stamp(hdr_stamp):
        """把消息时间戳统一成 Unix 时间（看门狗按 stamp 年龄判断流）。
        实车固件 /odom /scan /imu 用 esp_timer 上电秒数打戳（< 1e9，不是 Unix 时间），
        直接乘 1000 与 Date.now() 比会永远「超时」→ 看板误报位姿断流冻结。
        这类非 Unix 戳改用桥的收到时刻（与 realcar/clock_bridge.py 同口径）。"""
        s = hdr_stamp.sec + hdr_stamp.nanosec * 1e-9
        return s if s >= 1_000_000_000 else time.time()

    @classmethod
    def _pose_pack(cls, msg, src="amcl"):
        q = msg.pose.pose.orientation
        return {"x": msg.pose.pose.position.x, "y": msg.pose.pose.position.y,
                "theta": 2.0 * math.atan2(q.z, q.w),
                "cov": float(msg.pose.covariance[0]), "src": src,
                "stamp": cls._ros_stamp(msg.header.stamp)}

    def on_map(self, msg):
        if self._first["map"]:
            self._first["map"] = False
            log.info("%s 首条收到：%dx%d @ %.3f m/格", MAP_TOPIC,
                     msg.info.width, msg.info.height, msg.info.resolution)
        if (msg.header.stamp.sec, msg.header.stamp.nanosec) != self.map_stamp:
            self.map_stamp = (msg.header.stamp.sec, msg.header.stamp.nanosec)
            self.latest["map"] = {
                "width": msg.info.width, "height": msg.info.height,
                "resolution": float(msg.info.resolution),
                "origin": [msg.info.origin.position.x, msg.info.origin.position.y],
                "data": base64.b64encode(bytes([(b + 128) & 0xFF for b in msg.data])).decode()}
            self.map_dirty = True

    def on_scan(self, msg):
        if self._first["scan"]:
            self._first["scan"] = False
            log.info("%s 首条收到：%d 束 · range_max=%.2f m", SCAN_TOPIC,
                     len(msg.ranges), msg.range_max)
        self.latest["scan"] = {
            "angle_min": float(msg.angle_min), "angle_increment": float(msg.angle_increment),
            "range_max": float(msg.range_max), "ranges": list(msg.ranges),
            "stamp": self._ros_stamp(msg.header.stamp)}
        self.counters["scan"] = self.counters.get("scan", 0) + 1
        self.vers["scan"] = self.vers.get("scan", 0) + 1

    def on_image(self, msg):
        if self._first["image"]:
            self._first["image"] = False
            log.info("%s 首条收到：%dx%d %s", IMAGE_TOPIC, msg.width, msg.height, msg.encoding)
        self.latest["image"] = msg       # 编码挪到 sender 线程
        self.counters["image"] = self.counters.get("image", 0) + 1
        self.vers["image"] = self.vers.get("image", 0) + 1

    def on_detections(self, msg):
        """实车 /detections（G42 lab5 口径）：bbox 原图 640×480 像素空间，只搬运不换算。
        首条留痕（含原图 header 帧号）；后续只 stash＋计数，上屏节流在 sender。"""
        if self._first["detections"]:
            self._first["detections"] = False
            log.info("%s 首条收到：%d 框（帧 %s）", DETECTIONS_TOPIC,
                     len(msg.detections), str(msg.header.stamp.sec) + "." +
                     str(msg.header.stamp.nanosec)[:3])
        boxes = []
        for d in msg.detections:
            for hyp in d.results:
                boxes.append({
                    "class_id": str(hyp.hypothesis.class_id),
                    "score": float(hyp.hypothesis.score),
                    "cx": float(d.bbox.center.position.x),
                    "cy": float(d.bbox.center.position.y),
                    "w": float(d.bbox.size_x),
                    "h": float(d.bbox.size_y)})
        self.latest["detections"] = {
            "boxes": boxes,
            "stamp": self._ros_stamp(msg.header.stamp)}
        self.counters["detections"] = self.counters.get("detections", 0) + 1
        self.vers["detections"] = self.vers.get("detections", 0) + 1

    def on_plan_event(self, msg):
        try:
            ev = json.loads(msg.data)
        except (json.JSONDecodeError, AttributeError) as e:
            chain_append({"type": "chain_error", "bad": str(e)[:200],
                          "note": "plan_events 非 JSON"})
            log.warning("plan_events 非 JSON：%s", str(e)[:200])
            return
        ev = dict(ev)
        ev["type"] = ev.get("type", "unknown")
        if ev["type"] == "audit":
            self.audit_total += 1
            if not ev.get("ok", True):
                self.audit_rejected += 1
                log.warning("审计拒绝：%s · %s", json.dumps(ev.get("call", {}),
                            ensure_ascii=False)[:120], str(ev.get("reason", ""))[:200])
        ev = chain_append(ev)            # 赋时＋单调＋落盘（单一时钟源）
        socketio.emit("plan_event", ev)
        socketio.emit("chain", ev)
        self.counters["events"] = self.counters.get("events", 0) + 1

    # --- sender 线程：节流＋编码＋上屏 ---
    def sender(self):
        try:
            import cv2
            import numpy as np
        except ImportError:
            cv2 = np = None
        while True:
            t = time.time()
            # 位姿 10 Hz（仅新消息——旧实现无限重发最后一条，数据源死亡看门狗失明，D7）
            if ("pose" in self.latest and self.vers.get("pose", 0) != self.sent_ver.get("pose", -1)
                    and t - self.sent_at.get("pose", 0) >= 0.1):
                self.sent_at["pose"] = t
                self.sent_ver["pose"] = self.vers["pose"]
                socketio.emit("pose", self.latest["pose"])
            # 地图：仅变化时发（低频，节流口径溯源：/map 变化才重发）
            if self.map_dirty and t - self.sent_at.get("map", 0) >= 1.0:
                self.map_dirty = False
                self.sent_at["map"] = t
                socketio.emit("map", self.latest.get("map"))
            # 雷达 ~5 Hz（仅新消息）
            if ("scan" in self.latest and self.vers.get("scan", 0) != self.sent_ver.get("scan", -1)
                    and t - self.sent_at.get("scan", 0) >= 0.2):
                self.sent_at["scan"] = t
                self.sent_ver["scan"] = self.vers["scan"]
                socketio.emit("scan", self.latest["scan"])
            # 图像：相机源 ~2.7 Hz，节流 0.5s→0.15s 让每一帧都及时上屏（原来隔帧丢 → 看板卡顿）
            if ("image" in self.latest and self.vers.get("image", 0) != self.sent_ver.get("image", -1)
                    and t - self.sent_at.get("image", 0) >= 0.15):
                self.sent_at["image"] = t
                self.sent_ver["image"] = self.vers["image"]
                raw = self.latest["image"]
                if cv2 is not None:
                    try:
                        frame = _decode(raw, cv2, np)
                        if frame is not None:
                            h, w = frame.shape[:2]
                            scale = min(1.0, 480.0 / max(w, h))
                            if scale < 1.0:
                                frame = cv2.resize(frame, (int(w * scale), int(h * scale)))
                            ok, buf = cv2.imencode(".jpg", frame,
                                                  [cv2.IMWRITE_JPEG_QUALITY, 65])
                            if ok:
                                socketio.emit("image", {
                                    "src": "data:image/jpeg;base64," +
                                           base64.b64encode(buf.tobytes()).decode(),
                                    "w": frame.shape[1], "h": frame.shape[0],
                                    "orig_w": raw.width, "orig_h": raw.height,
                                    "stamp_sec": self._ros_stamp(raw.header.stamp)})
                    except Exception as e:  # 编码失败只留痕，不崩桥
                        chain_append({"type": "chain_error", "bad": str(e)[:200],
                                      "note": "image 编码失败"})
                        log.warning("image 编码失败：%s", str(e)[:200])
            # 检测 ~2 Hz（仅新消息）：bbox 原图空间原样转发，缩放由看板按 orig_w/h 换算
            if ("detections" in self.latest
                    and self.vers.get("detections", 0) != self.sent_ver.get("detections", -1)
                    and t - self.sent_at.get("detections", 0) >= 0.5):
                self.sent_at["detections"] = t
                self.sent_ver["detections"] = self.vers["detections"]
                socketio.emit("detections", self.latest["detections"])
            # 健康度 1 Hz：桥自测口径（收到什么报什么，不估不编）
            if t - self.sent_at.get("health", 0) >= 1.0:
                self.sent_at["health"] = t
                window = max(1e-9, t - self.last_hz_t)
                hz = {k: round(v / window, 2) for k, v in self.counters.items()}
                self.counters = {}
                self.last_hz_t = t
                socketio.emit("health", {
                    "hz": hz,
                    "pose_src": "amcl" if self.amcl_seen else "odom",
                    "audit_total": self.audit_total,
                    "audit_rejected": self.audit_rejected,
                    "chain_error": _chain_error_count})
            time.sleep(0.05)


bridge = Bridge()   # 模块级单例（纯数据＋方法，无 ROS 依赖）


def _decode(raw, cv2, np):
    """原始像素 → BGR ndarray；不支持的编码返回 None（诚实缺图，不编造）。
    实车 usb_cam 默认 pixel_format=yuyv（encoding 常为 yuyv/yuv422_yuy2），
    孪生桥为 rgb8/bgr8——两类都支持。"""
    enc = raw.encoding.lower()
    if enc in ("yuyv", "yuv422_yuy2"):
        arr = np.frombuffer(bytes(raw.data), dtype=np.uint8)
        return cv2.cvtColor(arr.reshape(raw.height, raw.width, 2), cv2.COLOR_YUV2BGR_YUYV)
    if enc in ("rgb8", "bgr8", "rgba8", "bgra8", "mono8"):
        arr = np.frombuffer(bytes(raw.data), dtype=np.uint8)
        if enc == "rgb8":
            return cv2.cvtColor(arr.reshape(raw.height, raw.width, 3), cv2.COLOR_RGB2BGR)
        if enc == "bgr8":
            return arr.reshape(raw.height, raw.width, 3).copy()
        if enc == "rgba8":
            return cv2.cvtColor(arr.reshape(raw.height, raw.width, 4), cv2.COLOR_RGBA2BGR)
        if enc == "bgra8":
            return cv2.cvtColor(arr.reshape(raw.height, raw.width, 4), cv2.COLOR_BGRA2BGR)
        return cv2.cvtColor(arr.reshape(raw.height, raw.width), cv2.COLOR_GRAY2BGR)
    return None


# ---------- SocketIO 下传事件 ----------
@socketio.on("connect")
def on_connect():
    """晚连浏览器回放最后真实数据（静态图只发一次，连接时才需要补发；非编造）。
    注意：必须带 to=request.sid 定向发送——实测 flask_socketio 在 connect 处理器里
    直接 socketio.emit(...) 广播收不到（连接尚未加入房间），导致看板"没有地图/位姿"。"""
    log.info("浏览器连接：%s", _request_remote())
    sid = getattr(request, "sid", None)
    if bridge.latest.get("map"):
        socketio.emit("map", bridge.latest["map"], to=sid)
    if bridge.latest.get("pose"):
        socketio.emit("pose", bridge.latest["pose"], to=sid)
    if bridge.latest.get("detections"):
        socketio.emit("detections", bridge.latest["detections"], to=sid)


@socketio.on("disconnect")
def on_disconnect():
    log.info("浏览器断开：%s", _request_remote())


@socketio.on("nl_instruction")
def on_nl_instruction(data):
    text = (data or {}).get("text", "") if isinstance(data, dict) else str(data)
    if not text.strip():
        return
    log.info("收到指令（%d 字）：%s", len(text), text[:80])
    ev = chain_append({"type": "instruction", "text": text})
    if pub_instruction is not None:
        pub_instruction.publish(String(data=text))
    socketio.emit("chain", ev)
    socketio.emit("plan_event", ev)   # 指令卡片（卡片流第一段）


def _append_ui_event(ev, delayed=False):
    """前端看门狗事件入链。桥打时间戳（单一时钟源）；client_ts 保留前端观测时刻；
    delayed=true 仅当事件是断网期间积压后补传的（前端 live 标记为假）。按 event_id 去重。"""
    if not isinstance(ev, dict):
        return
    eid = ev.get("event_id")
    if eid:
        if eid in _seen_ui_events:
            return
        _seen_ui_events.append(eid)
    row = {"type": ev.get("type", "unknown"), "panel": ev.get("panel", "")}
    if ev.get("client_ts"):
        row["client_ts"] = ev["client_ts"]
    if delayed and not ev.get("live"):
        row["delayed"] = True
    out = chain_append(row)
    log.info("前端事件：%s %s%s", out["type"], out.get("panel", ""),
             "（补传）" if out.get("delayed") else "")
    socketio.emit("chain", out)


@socketio.on("ui_event")
def on_ui_event(data):
    _append_ui_event(data)


@socketio.on("ui_event_backlog")
def on_ui_event_backlog(payload):
    """断网期间前端积压的 offline/online 事件，重连后整批补传。
    ts 由桥按接收时刻赋（delayed=true），不冒充断线发生时刻；发生时刻见 client_ts。"""
    evs = payload if isinstance(payload, list) else [payload]
    for ev in evs:
        _append_ui_event(ev, delayed=True)


@socketio.on("estop")
def on_estop(data):
    ev = chain_append({"type": "estop", "note": (data or {}).get("note", "看板急停")})
    log.warning("急停：%s", ev["note"])
    if pub_estop is not None:
        pub_estop.publish(String(data="STOP"))
    socketio.emit("chain", ev)


def _request_remote():
    try:
        from flask import request
        return request.environ.get("REMOTE_ADDR", "?")
    except RuntimeError:
        return "?"


# ---------- 主流程 ----------
def main():
    global pub_instruction, pub_estop
    rclpy.init()                       # 先 init 再起线程（T10 纪律）
    node = rclpy.create_node("web_bridge")
    # QoS 分三类（实测坑）：
    #  传感器类（孪生桥 /scan /odom 为 BEST_EFFORT）→ BEST_EFFORT＋VOLATILE，与两类发布端都兼容；
    #  地图类（nav2 map_server 为 RELIABLE＋TRANSIENT_LOCAL，静态图只在订阅匹配时投递缓存）
    #  → RELIABLE＋TRANSIENT_LOCAL，否则 BEST_EFFORT 收不到缓存样本（本机实测）。
    #  检测类（实车 G42 detector_node 默认发布为 RELIABLE）→ RELIABLE＋VOLATILE：
    #  BEST_EFFORT 订阅与 RELIABLE 发布不匹配（无 ack），收不到框（2026-12-24 实车口径）。
    from rclpy.qos import (DurabilityPolicy, QoSProfile, ReliabilityPolicy,
                           HistoryPolicy)
    qos_sensor = QoSProfile(depth=10, reliability=ReliabilityPolicy.BEST_EFFORT,
                            durability=DurabilityPolicy.VOLATILE)
    qos_map = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                         durability=DurabilityPolicy.TRANSIENT_LOCAL,
                         history=HistoryPolicy.KEEP_LAST)
    qos_reliable = QoSProfile(depth=10, reliability=ReliabilityPolicy.RELIABLE,
                              durability=DurabilityPolicy.VOLATILE)
    # /amcl_pose 是 RELIABLE+TRANSIENT_LOCAL（静止时 AMCL 不更新，只在更新时发布一次）：
    # 用 volatile/best_effort 订阅收不到最后一条，看板静止时就没有位姿 → 对 amcl 话题用 latched QoS。
    qos_pose = (QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                           durability=DurabilityPolicy.TRANSIENT_LOCAL,
                           history=HistoryPolicy.KEEP_LAST)
                if "amcl" in POSE_TOPIC else qos_sensor)
    node.create_subscription(PoseWithCovarianceStamped, POSE_TOPIC, bridge.on_amcl, qos_pose)
    node.create_subscription(Odometry, ODOM_TOPIC, bridge.on_odom, qos_sensor)
    node.create_subscription(OccupancyGrid, MAP_TOPIC, bridge.on_map, qos_map)
    node.create_subscription(LaserScan, SCAN_TOPIC, bridge.on_scan, qos_sensor)
    node.create_subscription(Image, IMAGE_TOPIC, bridge.on_image, qos_sensor)
    if HAVE_VISION_MSGS:
        node.create_subscription(Detection2DArray, DETECTIONS_TOPIC,
                                 bridge.on_detections, qos_reliable)
    else:
        log.warning("vision_msgs 未安装：/detections 上屏关闭（桥照常起）。"
                    "小车主控补装：sudo apt install ros-humble-vision-msgs")
    node.create_subscription(String, EVENTS_TOPIC, bridge.on_plan_event, qos_sensor)
    pub_instruction = node.create_publisher(String, INSTRUCTION_TOPIC, 10)
    pub_estop = node.create_publisher(String, ESTOP_TOPIC, 10)
    spin_thread = threading.Thread(target=rclpy.spin, args=(node,), daemon=True)
    spin_thread.start()
    _chain_restore_baseline()
    socketio.start_background_task(bridge.sender)
    chain_append({"type": "bridge", "note": f"起 {POSE_TOPIC}|{ODOM_TOPIC} {MAP_TOPIC} "
                                            f"{SCAN_TOPIC} {IMAGE_TOPIC} "
                                            f"{DETECTIONS_TOPIC if HAVE_VISION_MSGS else '(无vision_msgs)'} "
                                            f"{EVENTS_TOPIC}"})
    log.info("看板桥起：http://0.0.0.0:%d  chain=%s 日志=%s",
             BRIDGE_PORT, CHAIN_PATH, LOG_DIR / "web_bridge.log")
    log.info("订阅：%s|%s %s %s %s %s %s（QoS：传感器 BEST_EFFORT，地图 TRANSIENT_LOCAL，检测 RELIABLE）",
             POSE_TOPIC, ODOM_TOPIC, MAP_TOPIC, SCAN_TOPIC, IMAGE_TOPIC,
             DETECTIONS_TOPIC if HAVE_VISION_MSGS else "—", EVENTS_TOPIC)
    socketio.run(app, host="0.0.0.0", port=BRIDGE_PORT, allow_unsafe_werkzeug=True)


if __name__ == "__main__":
    main()
