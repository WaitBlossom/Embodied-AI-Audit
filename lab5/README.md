# 第5课实验：相机接入、标定与检测部署 ＋ 混淆矩阵实测与工作阈值

主题一句话：**像素是方向，不是位置。** 把相机接进来、把内外参标出来、把 YOLO-n 用 ONNX 部署到边端，
然后在同一批场景上扫三档阈值，用混淆矩阵定出本组的**工作阈值**——这个阈值是第6课语义地图的入口门。

## 文件清单

| 文件 | 作用 | 要 ROS 吗 |
|---|---|---|
| `camera_node.py` | USB 相机接入：发 `/image_raw` 与 `/camera_info` | 要 |
| `wifi_cam_bridge.py` | **本组实车相机（ESP32 WiFi 图传模块）桥接**：`/espRos/esp32camera`(domain 20, best_effort) → `/image_raw` + `/camera_info`（lab5/6/10/11 通用输入） | 要 |
| `cam_web_viewer.py` | 浏览器实时看 WiFi 相机：`http://localhost:8080/`（`/stream`、`/snapshot.jpg`） | 要 |
| `ROS2查看摄像头操作文档.md` | 相机链路启动顺序、浏览器查看、画面翻转、故障排查（**第 0 节 2026-12-20 最新**） | — |
| `camera_calib.py` | 棋盘格标定（8×6 内角点，格 0.024 m）→ `camera_info.yaml` | 不要 |
| `yolo_post.py` | **后处理单一真源**：`conf_th`（第一道门）→ NMS（第二道门） | 不要 |
| `detector_node.py` | 检测节点：ONNX Runtime CPU 推理 → `/detections` | 要 |
| `sys_stat_logger.py` | 三数捆记：FPS ＋ CPU 温度 ＋ 性能模式 | 要 |
| `conf_replay.py` | 三档阈值回放 → 混淆矩阵 → 判工作阈值 | 不要 |
| `selfcheck_yolo.py` | 两道门离线自检（合成输出，不需模型） | 不要 |
| `labels_sample.csv` | 20 场景标签表格式样例（10 公开 + 10 自选） | — |

`detector_node.py` 与 `conf_replay.py` **共用** `yolo_post.py` 里的 `parse_and_nms`。
这是刻意的：三档回放只允许改 `conf_th` 这一个自变量，任何"在线检测"和"离线回放"用到两套后处理的写法都会让结论不可比。

## 环境准备

```bash
source /opt/ros/humble/setup.bash          # 本机 ROS2 已装但默认没 source，rclpy 就在这之后才 import 得到
sudo apt install ros-humble-cv-bridge ros-humble-vision-msgs
pip3 install onnxruntime numpy opencv-python pyyaml
python3 -I selfcheck_yolo.py               # 不接硬件先自检，应全绿
```

## 实验5-1：相机接入、标定与检测部署

```bash
# ① 标定：拍 ≥10 张不同角度的棋盘格（拿平、角度要散）
mkdir -p calib_imgs && python3 -I camera_calib.py --images calib_imgs/ --out camera_info.yaml
#   看 RMS 重投影误差：>1 px 说明拍得不好，重拍。标定文件立刻备份！
cp camera_info.yaml ~/calib_backup_camera_info_$(date +%Y%m%d).yaml

# ② 接入：确认 /image_raw 与 /camera_info 都出来了
python3 camera_node.py --ros-args -p width:=640 -p height:=480 -p calib:=camera_info.yaml
ros2 topic hz /image_raw

# ③ 检测部署：另开一个终端
python3 detector_node.py --ros-args -p model:=yolo_n_320.onnx -p conf_th:=0.5
ros2 topic hz /image_raw      # 看推理链路有没有把帧拖下来
ros2 topic hz /detections

# ④ 三数捆记：另外开一个终端，跑满 60 s 以上再取数
python3 sys_stat_logger.py --topic /detections --out three_numbers_组4.csv --period 5
cat /sys/devices/system/cpu/cpufreq/policy0/scaling_governor   # powersave 还是 performance
```

**报告里报 FPS 必须三数同框**：`__ FPS @ __ ℃, governor=__`。
只写一个 FPS 数字的结论无效——降频的树莓派和满血模式下的 5 FPS 是两件完全不同的事。

## 实验5-2：混淆矩阵实测与工作阈值

```bash
# ① 备场景：10 公开 + 10 自选 = 20 场景，按 labels_sample.csv 的格式写标签表
#    gt_count 是该场景里真实存在的目标个数（0 表示空场）
# ② 三档回放：同一批图，只改 conf_th
python3 -I conf_replay.py --images scenarios/ --labels labels.csv \
    --model yolo_n_320.onnx --thresholds 0.3 0.5 0.7 --out confusion_matrix_组4.csv
```

输出形如（20 场景 × 3 档 = 60 次计数）：

```
 conf_th   TP   FP   FN   TN       P       R      F1
    0.30   15    4    1    0   ...
    0.50   14    2    2    2   ...
    0.70   10    0    6    4   ...
```

**怎么定工作阈值**：看谁更不可接受。
漏检（FN）不可接受 → 往低阈值走（宁误报勿漏报，比如"地上有没有障碍物"）；
误报（FP）不可接受 → 往高阈值走（宁漏报勿误报，比如"要不要抓这个杯子"）。
选完把理由写进报告——第6课 `semantic_mapper.py --conf-th` 就填这个数，**别两处填不同值**。

## 纪律

- **标定文件备份、相机别挪。** 相机一动，`fx`、`cx` 全变，第6课的方位角直接歪，卷尺抽查会全线偏移。
- **三档回放只改参数不改代码。** 换了代码再比阈值，比的是两件事混在一起，结论无效。
- **性能模式要如实记录。** 别为了数字好看偷偷把 governor 改成 performance 而不写进报告。
- **本课不驱动实车**：只发 `/detections`、只写 CSV，不调用任何运动接口。

## 交付物

1. `camera_info.yaml` ＋ 标定 RMS 与有效图片数
2. `three_numbers_组4.csv`（三数捆记，≥60 s）
3. `confusion_matrix_组4.csv`（20 场景 × 3 档）
4. 一页结论：本组工作阈值 = ___，P/R 取舍理由 = ___

## 与第6课的接口

`conf_th`（工作阈值）→ 第6课语义地图的**入口门**；`/detections` 的 bbox 约定为**原图像素空间**（`detector_node.py` 已把 320 空间的框按比例缩放回 640×480）。
