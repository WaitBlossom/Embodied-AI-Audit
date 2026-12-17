#!/bin/bash
# probe_esptool.sh — 单独测 esptool 能否连上/复位板子
set +u
PORT=${1:-/dev/ttyUSB0}
pkill -9 -f "micro_ros[_]agent" 2>/dev/null && sleep 2
cd /home/lr/esp/esp-idf && source ./export.sh >/dev/null 2>&1
cd /home/lr
echo "=== flash_id (--after hard_reset) ==="
python3 -m esptool --chip esp32s3 -p $PORT -b 115200 --after hard_reset flash_id 2>&1 | tail -20
echo
echo "=== 复位后 3s 内串口有输出吗（115200）==="
MCU_PORT=$PORT NO_RESET=1 timeout 8 python3 -c "
import os,serial,time
s=serial.Serial(os.environ['MCU_PORT'],115200,timeout=0.2)
s.setDTR(False); s.setRTS(False)
t=time.time(); b=b''
while time.time()-t<5:
    n=s.in_waiting
    if n: b+=s.read(n)
    time.sleep(0.05)
s.close()
print('收到',len(b),'字节')
print(repr(b[:300]))
"
