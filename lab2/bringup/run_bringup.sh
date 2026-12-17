#!/bin/bash
# run_bringup.sh — 一条命令起机（先 source 好两套环境，再跑 launch）
# 用法：bash run_bringup.sh [tf_x] [tf_y] [tf_z]
#
# 说明：
#   * micro_ros_agent 二进制依赖 micro-ROS 运行时库 → 先 source microros_ws
#   * robot_bringup / ydlidar_ros2_driver 两个包 → source ros2_ws
set -e

source /opt/ros/humble/setup.bash
source /home/lr/microros_ws/install/setup.bash 2>/dev/null || true   # micro-ROS agent 库
source /home/lr/ros2_ws/install/setup.bash      # robot_bringup + ydlidar

TF_X=${1:-0.00}
TF_Y=${2:-0.00}
TF_Z=${3:-0.00}

echo "[run_bringup] tf = ($TF_X, $TF_Y, $TF_Z)  (TF 值须卷尺实测回填)"
exec ros2 launch robot_bringup robot_bringup.launch.py \
    tf_x:="$TF_X" tf_y:="$TF_Y" tf_z:="$TF_Z"
