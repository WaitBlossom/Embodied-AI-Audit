#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_syntax.py —— 对 lab5/lab6 全部脚本做语法编译检查（不 import，故不需要 rclpy/cv2/onnxruntime）。
用途：树莓派上装环境之前，先在开发机上把语法错误一次性筛掉。
用法：cd ~/ProjectLab && python3 -I check_syntax.py
"""

import glob
import os
import py_compile
import shutil
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
PKGS = ["lab5", "lab6", "lab7"]

bad = 0
files = []
for p in PKGS:
    files += sorted(glob.glob(os.path.join(ROOT, p, "*.py")))
for f in files:
    rel = os.path.relpath(f, ROOT)
    try:
        py_compile.compile(f, doraise=True)
        print(f"  OK   {rel}")
    except py_compile.PyCompileError as e:
        print(f" FAIL  {rel}\n{e}")
        bad += 1

for p in PKGS:                                  # 清掉编译产物，别无脑留在仓库里
    shutil.rmtree(os.path.join(ROOT, p, "__pycache__"), ignore_errors=True)

print(f"\n共 {len(files)} 个文件，失败 {bad} 个。")
sys.exit(1 if bad else 0)
