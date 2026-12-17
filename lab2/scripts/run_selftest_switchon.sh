#!/bin/bash
# run_selftest_switchon.sh — 电源开关打开后重跑自检（直接走 /dev/ttyUSB0，绕过失效的别名）
#
# 背景：USB 拔插后 usbipd 只透传了一个设备，MCU 落在虚拟端口 1-1，
#       被 udev 错命名成 robot_lidar，/dev/robot_mcu 不存在。
# 前提：车轮架空 + 电源开关 ON（自检会让 4 轮以 85% 占空比正反转约 16s）
set +u
L2=/home/lr/ProjectLab/lab2
mkdir -p $L2/logs

echo "=== 用 ttyUSB0（已识别为 MCU）==="
MCU_PORT=/dev/ttyUSB0 python3 $L2/scripts/capture_boot.py 45 $L2/logs/boot_switchon.log

echo
echo "=== 自检结论 ==="
tr -d '\000' < $L2/logs/boot_switchon.log | grep -aE '静置基线|自检判定|M[1-4]\(|✓|★|死区|duty=' | head -40
