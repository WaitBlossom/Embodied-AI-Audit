#!/usr/bin/env python3
"""probe_port.py — 判定串口上挂的是 MCU(ESP32) 还是 雷达(YDLIDAR)

判据：
  * 雷达：0xAA 0x55 帧头高频出现，且在 115200 下就有大量数据
  * MCU ：跑固件时输出 ASCII 日志（ESP-ROM / app_main / S2: / 自检…）；
          跑 micro-ROS 时在 460800 输出 XRCE 二进制

用法：python3 probe_port.py [/dev/ttyUSB0]
"""
import os
import sys
import time

import serial

PORT = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('MCU_PORT', '/dev/ttyUSB0')
MARKERS = [b'XRCE', b'ESP-ROM', b'app_main', b'S2:', b'boot.esp32s3',
           b'micro-ROS', b'rst:', b'\xe8\x87\xaa\xe6\xa3\x80']
HEADER = bytes([0xAA, 0x55])


def grab(baud, seconds=3.0):
    try:
        s = serial.Serial(PORT, baud, timeout=0.2)
    except Exception as e:
        return None, f'OPEN FAIL {e}'
    s.setDTR(False)
    s.setRTS(False)
    time.sleep(0.2)
    s.reset_input_buffer()
    t = time.time()
    buf = bytearray()
    while time.time() - t < seconds:
        n = s.in_waiting
        if n:
            buf += s.read(n)
        time.sleep(0.02)
    s.close()
    return bytes(buf), None


for baud in (115200, 460800):
    buf, err = grab(baud)
    print(f'--- {baud} baud ---')
    if err:
        print(' ', err)
        continue
    n = len(buf)
    print(f'  收到 {n} 字节  ({n/3.0:.0f} B/s)')
    aa55 = buf.count(HEADER)
    print(f'  0xAA55 出现 {aa55} 次')
    hits = [m.decode(errors="replace") for m in MARKERS if m in buf]
    print(f'  ASCII 标记命中: {hits if hits else "无"}')
    txt = ''.join(chr(c) if 32 <= c < 127 else '.' for c in buf[:160])
    print(f'  前 160 字节: {txt}')
    print()
