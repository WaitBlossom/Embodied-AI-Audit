#!/bin/bash
# post_battery.sh — 电源开关打开后重跑自检 + 起 agent + 连通性检查
#
# 前提：车轮架空（自检会让 4 轮正反转约 16s）且车上电源开关在 ON
# 用法：bash /home/lr/ProjectLab/lab2/scripts/post_battery.sh
#
# ⚠️ 不要 set -u —— ROS 的 setup.bash 会引用未定义变量而报错
set +u
L2=/home/lr/ProjectLab/lab2
AG=/home/lr/microros_ws/install/micro_ros_agent/lib/micro_ros_agent/micro_ros_agent
BAUD=460800
mkdir -p $L2/logs

echo "############ 0) 串口状态 ############"
ls -l /dev/robot_mcu 2>&1 || { echo "✗ 别名没了，先跑 scripts/hw_state.sh 排查"; exit 1; }
pkill -9 -f "micro_ros[_]agent" 2>/dev/null && { echo "  已停旧 agent"; sleep 2; }

echo
echo "############ 1) 重跑开机自检（硬复位 + 抓 45s）############"
python3 $L2/scripts/capture_boot.py 45 $L2/logs/boot_switchon.log

echo
echo "############ 2) 自检结论 ############"
tr -d '\000' < $L2/logs/boot_switchon.log | grep -aE '静置基线|自检判定|M[1-4]\(|✓|★|死区|duty=' | head -40

echo
echo "############ 3) 起 agent ############"
source /opt/ros/humble/setup.bash
source /home/lr/microros_ws/install/setup.bash
export ROS_DOMAIN_ID=0
nohup "$AG" serial --dev /dev/robot_mcu --baudrate $BAUD -v4 \
      > $L2/logs/agent.log 2>&1 &
echo "  agent pid=$!"
sleep 8
tail -12 $L2/logs/agent.log

echo
echo "############ 4) 话题 ############"
timeout 15 ros2 topic list 2>&1

echo
echo "############ 5) /odom 频率基线 ############"
timeout 14 ros2 topic hz /odom 2>&1 | head -4
