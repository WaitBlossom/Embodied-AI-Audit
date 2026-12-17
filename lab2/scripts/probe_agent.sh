#!/bin/bash
set +u
AG=/home/lr/microros_ws/install/micro_ros_agent/lib/micro_ros_agent/micro_ros_agent

echo "=== 1) 不 source 任何东西 ==="
"$AG" --help 2>&1 | head -3

echo
echo "=== 2) 只 source ROS ==="
source /opt/ros/humble/setup.bash 2>/dev/null
"$AG" --help 2>&1 | head -3

echo
echo "=== 3) 再 source microros_ws ==="
source /home/lr/microros_ws/install/setup.bash 2>/dev/null
"$AG" --help 2>&1 | head -12

echo
echo "=== 4) PATH 里含 micro_ros_agent 的条目 ==="
echo "$PATH" | tr ':' '\n' | grep -n micro_ros_agent

echo
echo "=== 5) ldd 缺失项 ==="
ldd "$AG" 2>&1 | grep -i 'not found'
