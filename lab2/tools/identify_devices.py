#!/usr/bin/env python3
"""identify_devices.py — 自动识别哪个串口是 MCU(ESP32-S3) / 雷达(EAI X3Pro)

原理：
  * 雷达(EAI X3Pro)：上电后持续输出点云数据流，帧头含 **0xAA 0x55**（YDLIDAR 协议）
  * MCU(ESP32-S3)  ：跑 micro-ROS 固件时发 XRCE 帧（含 'XRCE' 标识）；
                     若无 agent 则可能静默（此时用 esptool 可确认，见脚本末尾提示）

用法：python3 identify_devices.py
输出：每个 ttyUSBx 的角色判定 + 建议的 udev KERNELS 端口值
"""
import glob
import subprocess
import time

import serial

CANDIDATES = sorted(glob.glob("/dev/ttyUSB*"))
BAUDS = (115200, 460800)


def probe(port, baud, seconds=1.5):
    try:
        ser = serial.Serial(port, baud, timeout=0.3)
    except Exception as e:
        return None, f"OPEN FAIL({e})"
    end = time.time() + seconds
    buf = b""
    while time.time() < end:
        n = ser.in_waiting
        if n:
            buf += ser.read(n)
        time.sleep(0.05)
    ser.close()
    return buf, None


def usb_port(port):
    """返回该串口所在 USB 端口（用于 udev KERNELS）"""
    try:
        p = subprocess.run(["udevadm", "info", "-q", "path", "-n", port],
                           capture_output=True, text=True, timeout=5).stdout.strip()
        # 形如 /devices/platform/vhci_hcd.0/usb1/1-1/1-1:1.0/ttyUSB0/tty/ttyUSB0
        for part in p.split("/"):
            if ":" in part and part.endswith(":1.0"):
                return part          # e.g. 1-1:1.0
    except Exception:
        pass
    return "?"


def main():
    print("=== 串口设备识别 ===")
    found = {}
    for port in CANDIDATES:
        verdict = "?"
        detail = ""
        for baud in BAUDS:
            buf, err = probe(port, baud)
            if err:
                detail += f" [{baud}:{err}]"
                continue
            if not buf:
                detail += f" [{baud}:0B]"
                continue
            if b"XRCE" in buf:
                verdict = "MCU (ESP32-S3, micro-ROS XRCE)"
                detail += f" [{baud}:{len(buf)}B XRCE]"
                break
            if b"\xaa\x55" in buf or b"\x55\xaa" in buf:
                verdict = "雷达 (EAI X3Pro, aa55 帧头)"
                detail += f" [{baud}:{len(buf)}B aa55]"
                break
            detail += f" [{baud}:{len(buf)}B 未知]"
        if verdict == "?" and detail:
            verdict = "未知(可能是静默 MCU —— 用 esptool 确认)"
        port_id = usb_port(port)
        found[port] = (verdict, port_id)
        print(f"{port}  ->  {verdict}   (USB端口 {port_id}){detail}")

    print()
    print("=== 建议 udev KERNELS 规则 ===")
    for port, (verdict, pid) in found.items():
        if "MCU" in verdict:
            print(f'SUBSYSTEM=="tty", ATTRS{{idVendor}}=="10c4", ATTRS{{idProduct}}=="ea60", KERNELS=="{pid}", SYMLINK+="robot_mcu", MODE="0666"')
        elif "雷达" in verdict:
            print(f'SUBSYSTEM=="tty", ATTRS{{idVendor}}=="10c4", ATTRS{{idProduct}}=="ea60", KERNELS=="{pid}", SYMLINK+="robot_lidar", MODE="0666"')
    print()
    print("提示：若 MCU 判定为未知/0B，可先用 esptool 确认：")
    print("  esptool.py --chip esp32s3 -p /dev/ttyUSBx flash_id")


if __name__ == "__main__":
    main()
