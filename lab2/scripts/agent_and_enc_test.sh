#!/bin/bash
# agent_and_enc_test.sh — 板子已跑完自检后：起 agent + 话题/频率 + 编码器手转测试
#
# ⚠️ 两个坑（都已修）：
#   1. 不要 set -u —— ROS setup.bash 会引用未定义变量
#   2. 必须同时 source microros_ws，否则 micro_ros_agent 缺
#      librmw_fastrtps_shared_cpp.so / libmicro_ros_msgs__rosidl_typesupport_cpp.so
#      且要用绝对路径（PATH 里的 micro_ros_agent 会撞到同名目录 → "Permission denied"）
set +u
L2=/home/lr/ProjectLab/lab2
AG=/home/lr/microros_ws/install/micro_ros_agent/lib/micro_ros_agent/micro_ros_agent
BAUD=${1:-460800}
mkdir -p $L2/logs

pkill -9 -f micro_ros_agent 2>/dev/null && { echo "已停旧 agent"; sleep 2; }

source /opt/ros/humble/setup.bash
source /home/lr/microros_ws/install/setup.bash
export ROS_DOMAIN_ID=0

echo "=== 起 agent (baud=$BAUD) ==="
nohup "$AG" serial --dev /dev/robot_mcu --baudrate $BAUD -v4 \
      > $L2/logs/agent.log 2>&1 &
echo "  pid=$!"
sleep 8

echo
echo "=== agent 日志尾 ==="
tail -20 $L2/logs/agent.log

echo
echo "=== 话题列表 ==="
timeout 15 ros2 topic list 2>&1

echo
echo "=== /odom 频率 ==="
timeout 14 ros2 topic hz /odom 2>&1 | head -4
