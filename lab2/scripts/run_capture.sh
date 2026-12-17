#!/bin/bash
# run_capture.sh — 抓开机自检日志（先确保没有 agent 占用串口）
set -u
L2=/home/lr/ProjectLab/lab2
mkdir -p $L2/logs

echo "=== 0) 串口状态 ==="
ls -l /dev/robot_mcu 2>&1
pgrep -af micro_ros_agent && { echo "! 停掉 agent"; pkill -9 -f micro_ros_agent; sleep 2; }

echo
echo "=== 1) 抓日志 ==="
python3 $L2/scripts/capture_boot.py 45 $L2/logs/boot.log

echo
echo "=== 2) 取关键行 ==="
grep -nE '静置基线|自检|判定|M1\(|M2\(|M3\(|M4\(|死区|duty|S2|app_main|ERROR|WARN' $L2/logs/boot.log | head -80
