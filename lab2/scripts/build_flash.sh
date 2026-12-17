#!/bin/bash
# build_flash.sh — 编译并烧录 s2_esp32_usb 固件（第2课 C02）
# ⚠️ 固件带 MOTOR_SELFTEST/MOTOR_DEADZONE_SWEEP，烧完复位后 4 轮会正反转约 22s —— 请先架空车轮！
set -e
PROJ=/home/lr/s2_esp32_usb
PORT=/dev/robot_mcu

export IDF_SKIP_CHECK_SUBMODULES=1
export IDF_TOOLS_PATH=/home/lr/.espressif

echo "=== 0) 环境 ==="
[ -e "$PORT" ] || { echo "✗ $PORT 不存在（udev 别名未生效 / 板子没透传）"; exit 1; }
echo "  $PORT -> $(readlink $PORT)"
pgrep -f micro_ros_agent >/dev/null && { echo "! 先停掉 agent"; pkill -9 -f micro_ros_agent; sleep 2; }

echo
echo "=== 1) 载入 ESP-IDF ==="
cd /home/lr/esp/esp-idf && source ./export.sh >/dev/null 2>&1
echo "  IDF_PATH=$IDF_PATH"

echo
echo "=== 2) 编译 ==="
cd $PROJ
idf.py build 2>&1 | tail -25

echo
echo "=== 3) 烧录 ==="
cat build/flash_args
idf.py -p $PORT -b 460800 flash 2>&1 | tail -20

echo
echo "=== 4) 产物确认 ==="
ls -l build/s2_esp32.bin
md5sum build/s2_esp32.bin
