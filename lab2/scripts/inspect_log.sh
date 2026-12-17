#!/bin/bash
# inspect_log.sh <日志文件> — 查看抓到的串口日志里有没有自检内容
set +u
L="$1"
echo "=== 文件 ==="
ls -l "$L"
echo
echo "=== 前 200 字节 ==="
head -c 200 "$L" | cat -v
echo
echo
echo "=== 自检关键字 ==="
tr -d '\000' < "$L" | grep -aE '静置基线|自检判定|M[1-4]\(|ESP-ROM|app_main|S2:|死区' | head -25
echo
echo "=== 可打印字符占比 ==="
total=$(wc -c < "$L")
printable=$(tr -dc '[:print:]\n' < "$L" | wc -c)
echo "总 $total 字节，可打印 $printable 字节"
