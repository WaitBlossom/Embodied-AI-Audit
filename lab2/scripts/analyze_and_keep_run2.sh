#!/bin/bash
# analyze_and_keep_run2.sh — 保存 run2 结果并拆解
set +u
L2=/home/lr/ProjectLab/lab2
cp "$L2/data/real_calib_20261013.json" "$L2/data/real_calib_20261013_run2.json"
python3 "$L2/scripts/analyze_calib.py" "$L2/data/real_calib_20261013_run2.json"
