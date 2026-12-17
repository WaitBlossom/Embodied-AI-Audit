#!/usr/bin/env python3
"""capture_boot.py — 硬复位板子并抓 115200 开机日志（含电机/编码器自检结论）

复位时序用 esptool 的 classic default_reset（DTR→GPIO0, RTS→EN）。
读取期间不乱动 DTR/RTS，避免二次复位。

用法：python3 capture_boot.py [秒数] [输出文件]
"""
import os
import sys
import time

import serial

PORT = os.environ.get('MCU_PORT', '/dev/robot_mcu')
BAUD = 115200
DUR = float(sys.argv[1]) if len(sys.argv) > 1 else 45.0
OUT = sys.argv[2] if len(sys.argv) > 2 else '/tmp/boot.log'


def main():
    ser = serial.Serial(PORT, BAUD, timeout=0.1)
    if os.environ.get('NO_RESET'):
        # 复位交给外部（esptool / 手动按 RST），本脚本只读
        ser.setDTR(False)
        ser.setRTS(False)
    else:
        # classic hard reset
        # ⚠️ 实测这套自写时序在这块板上不生效（板子不复位，抓到的全是
        #    上一次运行的 XRCE 噪声）→ 请优先用 NO_RESET=1 搭配
        #    esptool --after hard_reset，或直接手动按板上 RST 键
        ser.setDTR(False)
        ser.setRTS(True)          # EN = LOW  → 芯片进复位
        time.sleep(0.15)
        ser.setRTS(False)         # EN = HIGH → 释放复位，正常启动
        time.sleep(0.05)
        ser.setDTR(False)
    ser.reset_input_buffer()

    t0 = time.time()
    buf = bytearray()
    with open(OUT, 'wb') as f:
        while time.time() - t0 < DUR:
            n = ser.in_waiting
            if n:
                chunk = ser.read(n)
                buf += chunk
                f.write(chunk)
                f.flush()
            time.sleep(0.02)
    ser.close()

    text = buf.decode('utf-8', 'replace')
    print(f"[capture] {len(buf)} 字节 / {DUR}s → {OUT}\n")
    print(text)


if __name__ == '__main__':
    main()
