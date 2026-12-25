#!/bin/bash
# run_dashboard.sh —— 一键起 lab10_11 看板三件套（桥 :5000 + agent_serve 驻场）
# 用法（WSL，ProjectLab）：
#   bash run_dashboard.sh --dry-run     # 干跑预演（不动底盘）
#   bash run_dashboard.sh               # 真执行（需 Nav2 /navigate_to_pose 在线）
# 依赖环境：/opt/ros/humble；lab7/set_env.sh（LLM）；lab10_11/set_env_vlm.sh（千问 VLM）
set +u
cd "$(dirname "$0")"
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-20}
[ -f ../lab7/set_env.sh ] && source ../lab7/set_env.sh
if [ -f ./set_env_vlm.sh ]; then source ./set_env_vlm.sh
elif [ -f ../lab9/set_env_vlm.sh ]; then source ../lab9/set_env_vlm.sh; fi   # VLM=DeepSeek 口径
PY=.venv/bin/python
if [ ! -x "$PY" ] || ! $PY -c "import flask, flask_socketio, werkzeug" 2>/dev/null; then
  echo "[run_dashboard] .venv 不可用/缺依赖 → 运行 bash setup_venv.sh ..."
  bash setup_venv.sh
fi
mkdir -p logs
for p in $(pgrep -f 'dashboard/web_bridge[.]py|agent_serve[.]py'); do kill "$p" 2>/dev/null; done
sleep 1
setsid nohup $PY dashboard/web_bridge.py > logs/web_bridge.out 2>&1 < /dev/null &
sleep 1
setsid nohup $PY agent_serve.py "$@" > logs/agent_serve.out 2>&1 < /dev/null &
sleep 2
echo "=== 进程 ==="
pgrep -af 'dashboard/web_bridge[.]py|agent_serve[.]py' | grep -v pgrep || echo "(未启动，看 logs/web_bridge.out / logs/agent_serve.out)"
echo "=== 看板: http://127.0.0.1:${BRIDGE_PORT:-5000}/ ==="
echo "=== agent_serve 日志尾部 ==="
tail -n 6 logs/agent_serve.out 2>/dev/null
