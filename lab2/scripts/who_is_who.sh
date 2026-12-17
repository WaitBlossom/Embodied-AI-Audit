#!/bin/bash
# who_is_who.sh — 逐个串口判定身份，并打印 udev 别名指向
set +u
pkill -9 -f "micro_ros[_]agent" 2>/dev/null && sleep 2

echo "=== udev 别名指向 ==="
ls -l /dev/robot_mcu /dev/robot_lidar 2>&1
echo
echo "=== 所有 ttyUSB ==="
ls -l /dev/ttyUSB* 2>&1
echo
for p in /dev/ttyUSB*; do
  echo "########## $p ##########"
  python3 /home/lr/ProjectLab/lab2/scripts/probe_port.py "$p" 2>&1 | head -12
  echo
done
