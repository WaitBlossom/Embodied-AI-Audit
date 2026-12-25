#!/bin/bash
# setup_venv.sh —— 创建/修复 lab10_11/.venv（集成到 ProjectLab 后）
#   --system-site-packages 复用系统 python3 的 rclpy/cv2/openai/yaml；
#   仅额外安装 flask / flask-socketio（看板桥需要，含 werkzeug）。
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c "import flask, flask_socketio, werkzeug" 2>/dev/null; then
  echo "[setup_venv] 重建 .venv (--system-site-packages) ..."
  rm -rf .venv
  python3 -m venv --system-site-packages .venv
  .venv/bin/pip install -q flask flask-socketio
fi
source /opt/ros/humble/setup.bash
.venv/bin/python - <<'EOF'
import flask, flask_socketio, werkzeug, openai, cv2, yaml, rclpy  # noqa: F401
print("[setup_venv] OK: flask=%s flask_socketio rclpy openai cv2 yaml" % flask.__version__)
EOF
