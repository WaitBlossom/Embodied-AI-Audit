#!/bin/bash
# monitor_odom.sh — 持续监控 /odom 连续性 + agent 会话状态
# 用途：跑实验时后台运行，记录 /odom 消失的时刻，便于定位原因
# 用法：bash monitor_odom.sh          （Ctrl+C 停止）
#       bash monitor_odom.sh 600 &    （后台跑 600 秒）
source /opt/ros/humble/setup.bash 2>/dev/null

DURATION=${1:-0}          # 0 = 一直跑
LOG=/home/lr/sim2real/monitor_$(date +%H%M%S).log
mkdir -p /home/lr/sim2real

echo "监控中（日志: $LOG）"
echo "时间      /odom      频率   会话建立  会话关闭  板子重启"
echo "----------------------------------------------------------"

START=$(date +%s)
prev_closed=0

while true; do
  TS=$(date +%H:%M:%S)
  AGLOG=/tmp/agent_mcu.log

  SESS=$(grep -c 'session established' $AGLOG 2>/dev/null | tr -d '\n' || echo 0)
  CLOSED=$(grep -c 'session closed' $AGLOG 2>/dev/null | tr -d '\n' || echo 0)
  [ -z "$SESS" ] && SESS=0
  [ -z "$CLOSED" ] && CLOSED=0
  RESTART=""
  # 会话关闭数增加 → 说明板子曾断开（固件断线会自动重启重连）
  if [ "$CLOSED" -gt "$prev_closed" ] 2>/dev/null; then
    RESTART="<- 板子刚重连"
    prev_closed=$CLOSED
  fi

  if timeout 3 ros2 topic list 2>/dev/null | grep -q '^/odom$'; then
    RATE=$(timeout 4 ros2 topic hz /odom 2>&1 | grep -m1 average | awk '{print $3}' | tr -d '\n')
    [ -z "$RATE" ] && RATE="?"
    LINE=$(printf "%s  %-8s %-7s %-9s %-9s %s" "$TS" "OK" "$RATE" "$SESS" "$CLOSED" "$RESTART")
  else
    LINE=$(printf "%s  %-8s %-7s %-9s %-9s %s" "$TS" "MISSING!" "-" "$SESS" "$CLOSED" "$RESTART")
  fi

  echo "$LINE" | tee -a $LOG
  sleep 5

  if [ "$DURATION" -gt 0 ]; then
    NOW=$(date +%s)
    [ $((NOW - START)) -ge "$DURATION" ] && break
  fi
done

echo
echo "监控结束，日志: $LOG"
