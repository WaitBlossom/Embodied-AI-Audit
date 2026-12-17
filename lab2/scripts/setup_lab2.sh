#!/bin/bash
# setup_lab2.sh — 把第2课（C02）用到的代码归集到 ProjectLab/lab2/
# 复制而非移动：/mnt/d/DeepseekHarness/three/tests/*.sh 与 sim2real/run_real_hw.sh
# 仍引用原路径，移动会打断它们。
set -u
L2=/home/lr/ProjectLab/lab2
mkdir -p $L2/{firmware,sim2real,bringup,tools,udev,scripts,docs}

echo "=== 1) 固件源码（不含 build/ 与第三方 micro_ros 组件）==="
cp -a /home/lr/s2_esp32_usb/main            $L2/firmware/
cp -a /home/lr/s2_esp32_usb/CMakeLists.txt  $L2/firmware/
cp -a /home/lr/s2_esp32_usb/sdkconfig.defaults $L2/firmware/
cp -a /home/lr/s2_esp32_usb/app-colcon.meta $L2/firmware/
cp -a /home/lr/s2_esp32_usb/dependencies.lock $L2/firmware/
cp -a /home/lr/s2_esp32_usb/sdkconfig       $L2/firmware/ 2>/dev/null
ls -R $L2/firmware | head -20

echo
echo "=== 2) sim2real 工具链 + 数据 ==="
cp -a /home/lr/sim2real/. $L2/sim2real/
rm -rf $L2/sim2real/__pycache__
ls $L2/sim2real

echo
echo "=== 3) robot_bringup 包 ==="
cp -a /home/lr/ros2_ws/src/robot_bringup/. $L2/bringup/
find $L2/bringup -type f | head

echo
echo "=== 4) 设备识别工具 + udev 规则 ==="
cp -a /home/lr/robot_tools/identify_devices.py $L2/tools/
cp -a /home/lr/robot_tools/udev/99-robot.rules $L2/tools/
cp -a /etc/udev/rules.d/99-robot.rules $L2/udev/99-robot.rules.system 2>/dev/null
ls $L2/tools $L2/udev

echo
echo "=== 5) 相关文档 ==="
for f in S2_TASK_PLAN.md S2_USB_FLOW.md SIM2REAL_HW_CHECKLIST.md SIM2REAL_PREREG.md; do
  cp -a /mnt/d/DeepseekHarness/three/$f $L2/docs/ 2>/dev/null && echo "  ok $f"
done
ls $L2/docs

echo
echo "=== 6) 清理散落在 home 的临时脚本 ==="
rm -f /home/lr/hw_state.sh /home/lr/ident_step.sh /home/lr/probe_mcu.sh \
      /home/lr/find_fw.sh /home/lr/check_env.sh
echo "done"

echo
echo "=== lab2 总览 ==="
du -sh $L2; find $L2 -type f | wc -l
