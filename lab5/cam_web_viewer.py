#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cam_web_viewer.py —— 实时查看 WiFi 相机画面的网页 / MJPEG 服务。

订阅 /espRos/esp32camera(CompressedImage, domain20, best_effort)，转成 MJPEG 流。
浏览器打开 http://<WSL_IP>:8080/ 即可实时看到画面；多路客户端共享同一帧，互不阻塞。
最终项目"相机照片实时上传网页查看"就是在 /snapshot.jpg 这层加存储/上传逻辑即可。

端点：
  /             HTML 页面（内嵌 /stream 实时流）
  /stream       MJPEG 流（multipart/x-mixed-replace）
  /snapshot.jpg 当前帧单张 JPEG（供保存/上传）

画面方向：模块挂倒时画面是 180° 倒置的，默认 --flip -1（cv2.flip 180°）纠正。
若已在模块侧（TCP 8888）设好翻转，则用 --flip 0 关掉本节点翻转，避免叠加。

用法（先起 Windows 中转 + WSL agent + 给相机模块断电上电）：
  export ROS_DOMAIN_ID=20
  python3 cam_web_viewer.py --port 8080 --flip -1
"""

import argparse
import select
import socket
import threading

import cv2
import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, HistoryPolicy
from sensor_msgs.msg import CompressedImage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = """<!doctype html><html><head><meta charset="utf-8">
<title>G42 相机实时画面</title>
<style>body{background:#111;color:#eee;font-family:system-ui;margin:0;display:flex;flex-direction:column;align-items:center}
img{max-width:96vw;max-height:86vh;border:1px solid #333}footer{color:#888;font-size:12px;margin:8px}</style></head>
<body><h3>G42 WiFi 相机 · 实时画面</h3><img src="/stream"><footer>MJPEG · <a href="/snapshot.jpg" style="color:#6cf">保存当前帧</a></footer></body></html>"""


class FrameStore:
    """共享最新一帧 JPEG 字节 + 序号，供 HTTP 线程读取。"""

    def __init__(self):
        self._lock = threading.Condition()
        self._data = None
        self._seq = 0

    def put(self, data):
        with self._lock:
            self._data = data
            self._seq += 1
            self._lock.notify_all()

    def wait_next(self, last_seq, timeout=2.0):
        with self._lock:
            if self._seq != last_seq or self._data is None:
                return self._data, self._seq
            self._lock.wait(timeout)
            return self._data, self._seq

    def latest(self):
        with self._lock:
            return self._data


class CamSub(Node):
    def __init__(self, store, flip):
        super().__init__("cam_web_viewer")
        self.store = store
        self.flip = flip
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT,
                         history=HistoryPolicy.KEEP_LAST)
        self.create_subscription(CompressedImage, "/espRos/esp32camera", self.cb, qos)
        self.get_logger().info(f"订阅 /espRos/esp32camera(best_effort)，flip={flip}，等待帧…")

    def cb(self, msg):
        data = bytes(msg.data)
        if self.flip != 0:
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            if img is not None:
                img = cv2.flip(img, self.flip)
                ok, buf = cv2.imencode(".jpg", img)
                if ok:
                    data = buf.tobytes()
        self.store.put(data)


def _peer_closed(conn):
    """非阻塞探测对端是否已关闭（浏览器关标签/退出进程后 MJPEG 线程及时退出）。"""
    try:
        r, _, _ = select.select([conn], [], [], 0)
        if not r:
            return False
        return conn.recv(1, socket.MSG_PEEK) == b""
    except (OSError, ValueError):
        return True


class Handler(BaseHTTPRequestHandler):
    store = None

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/":
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/stream":
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            try:
                self.connection.settimeout(5.0)     # 写入卡死时不至于占住线程
            except OSError:
                pass
            seq = -1
            try:
                while not _peer_closed(self.connection):
                    data, seq = self.store.wait_next(seq, timeout=0.2)
                    if data is None:
                        continue
                    self.wfile.write(b"--frame\r\n")
                    self.wfile.write(b"Content-Type: image/jpeg\r\n")
                    self.wfile.write(f"Content-Length: {len(data)}\r\n\r\n".encode())
                    self.wfile.write(data)
                    self.wfile.write(b"\r\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError,
                    socket.timeout, OSError):
                pass
        elif self.path == "/snapshot.jpg":
            data = self.store.latest()
            if data is None:
                self.send_response(503)
                self.end_headers()
                self.wfile.write(b"no frame yet")
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            self.send_response(404)
            self.end_headers()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--flip", type=int, default=-1,
                    help="cv2.flip 码：-1=180°(默认，修倒置) 0=不翻 1=水平镜像 -1 之外同 180°")
    a = ap.parse_args()

    rclpy.init()
    store = FrameStore()
    node = CamSub(store, a.flip)
    Handler.store = store

    spin = threading.Thread(target=rclpy.spin, args=(node,), daemon=True)
    spin.start()

    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"打开浏览器访问  http://localhost:{a.port}/   （WSL 侧 http://{a.host}:{a.port}/）", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
