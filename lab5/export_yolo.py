#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""export_yolo.py —— 导出 YOLOv8n ONNX 到 320×320，供 lab5 detector_node / conf_replay 使用。

产物 yolov8n.onnx，输出形状 [1, 84, 2100]（4 框 + 80 类，v8 无 objectness），
与 yolo_post.parse_and_nms 的解析约定一致。导出后重命名为 yolo_n_320.onnx。
用法：python3 export_yolo.py
"""

from ultralytics import YOLO


def main():
    model = YOLO("yolov8n.pt")      # 首次运行自动下载预训练权重（约 6 MB）
    path = model.export(format="onnx", imgsz=320, opset=12, simplify=True)
    print(f"已导出：{path}")
    print("请执行：mv yolov8n.onnx yolo_n_320.onnx")


if __name__ == "__main__":
    main()
