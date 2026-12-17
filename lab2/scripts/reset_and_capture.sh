#!/bin/bash
# reset_and_capture.sh — 用 esptool 复位板子，然后抓开机自检日志
#
# 为什么不用 capture_boot.py 自带的 DTR/RTS 复位：实测在这块板上不生效
# （板子不复位，抓到的全是上次运行的 XRCE 噪声）。esptool 能进下载模式，
# 说明复位电路本身是通的，所以借 esptool 的 --after hard_reset 来复位。
#
# 前提：车轮架空 + 电源开关 ON
set +u
L2=/home/lr/ProjectLab/lab2
PORT=${1:-/dev/ttyUSB0}
mkdir -p $L2/logs

echo "=== 0) 停掉可能占口的 agent ==="
pkill -9 -f "micro_ros[_]agent" 2>/dev/null && sleep 2
echo "  port=$PORT"

echo
echo "=== 1) esptool 硬复位 ==="
cd /home/lr/esp/esp-idf && source ./export.sh >/dev/null 2>&1
cd /home/lr
python3 -m esptool --chip esp32s3 -p $PORT -b 115200 --after hard_reset flash_id 2>&1 | tail -6

echo
echo "=== 2) 立刻抓 45s ==="
MCU_PORT=$PORT NO_RESET=1 python3 $L2/scripts/capture_boot.py 45 $L2/logs/boot_switchon.log

echo
echo "=== 3) 自检结论 ==="
tr -d '\000' < $L2/logs/boot_switchon.log | grep -aE '静置基线|自检判定|M[1-4]\(|✓|★|死区|duty=|S2:' | head -40
