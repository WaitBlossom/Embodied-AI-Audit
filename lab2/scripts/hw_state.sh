#!/bin/bash
echo "=== lsusb ==="
lsusb 2>&1
echo "=== tty / 别名 ==="
ls -l /dev/ttyUSB* /dev/ttyACM* /dev/robot_* 2>&1
echo "=== udev 规则是否还在 ==="
ls -l /etc/udev/rules.d/99-robot.rules 2>&1
cat /etc/udev/rules.d/99-robot.rules 2>&1
echo "=== udev 是否认得这两个 usb 设备 ==="
udevadm trigger --dry-run --verbose 2>&1 | head -3
echo "=== kernel 最近 usb 事件 ==="
dmesg 2>/dev/null | tail -20
