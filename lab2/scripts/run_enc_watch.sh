#!/bin/bash
set +u
L2=/home/lr/ProjectLab/lab2
source /opt/ros/humble/setup.bash
source /home/lr/microros_ws/install/setup.bash
export ROS_DOMAIN_ID=0
python3 -u $L2/scripts/enc_watch.py 70 2>&1 | tee $L2/logs/enc_watch.log
