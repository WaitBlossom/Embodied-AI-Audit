#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_chessboard.py —— 生成可打印的棋盘格标定板（内角点 8×6，方格 24 mm）。

内角点 8×6 意味着方块是 9×7 个。按 300 DPI 生成 PNG，A4 横向、100% 比例打印即可得到 24 mm 方格。
打印后务必用尺子量 8 个方格 = 192 mm 校验，误差明显说明打印机缩放了（要重打）。
用法：python3 make_chessboard.py
"""

import cv2
import numpy as np

COLS, ROWS = 8, 6            # 内角点（camera_calib.py 默认 --cols 8 --rows 6）
SQUARE_MM = 24.0
DPI = 300
MM_PER_INCH = 25.4


def main():
    px = int(round(SQUARE_MM / MM_PER_INCH * DPI))     # 每格像素
    w = (COLS + 1) * px
    h = (ROWS + 1) * px
    board = np.zeros((h, w, 3), dtype=np.uint8)
    for r in range(ROWS + 1):
        for c in range(COLS + 1):
            if (r + c) % 2 == 0:
                board[r * px:(r + 1) * px, c * px:(c + 1) * px] = 255

    out = "chessboard_8x6_24mm.png"
    cv2.imwrite(out, board)
    wmm = (COLS + 1) * SQUARE_MM
    hmm = (ROWS + 1) * SQUARE_MM
    print(f"已生成 {out}：{w}×{h} px @ {DPI} DPI")
    print(f"打印尺寸应为 {wmm:.1f}×{hmm:.1f} mm（{COLS + 1}×{ROWS + 1} 格，每格 {SQUARE_MM} mm）")
    print("打印：A4 横向、100% 比例（不要选“适合页面/缩放”）。打印后量 8 格 = 192 mm 校验。")


if __name__ == "__main__":
    main()
