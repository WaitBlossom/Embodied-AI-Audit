# G42 · lab5（相机）＋ lab6（语义地图）实测操作卡

> 组号口径统一 **G42**（lab5/lab6 README 里的"组4"是旧称，交付物文件名一律用 G42）。
> 链路前提：相机是 **ESP32 WiFi 图传模块**（发 `/espRos/esp32camera` CompressedImage，domain 20），
> 不是 USB 摄像头。lab5 的 `camera_node.py` 是给 USB 写的，本组用 `wifi_cam_bridge.py` 桥接。

## 0. 交付物清单（做完对照打勾）

| 交付物 | 位置 | 状态 |
|---|---|---|
| `camera_info.yaml` ＋ 标定 RMS/有效图数 | `lab5/` | ☐ |
| `three_numbers_G42.csv`（三数捆记 ≥60 s） | `lab5/` | ☐ |
| `confusion_matrix_G42.csv`（20 场景 × 3 档） | `lab5/` | ☐ |
| 工作阈值结论页（阈值 + P/R 取舍理由） | `lab5/` | ☐ |
| `semantic_map_v1_G42.json` | `lab6/` | ☐ |
| `error_report_G42.csv` ＋ 误差归因结论 | `lab6/` | ☐ |
| 《场景物品清单》（含导出时 params） | `lab6/` | ☐ |
| 过期规则表（本组 τ 与理由） | `lab6/` | ☐ |

---

## 1. 前置准备（一次性）

1. **打印棋盘格**（内角点 8×6，方格 24 mm）：
   ```bash
   cd ~/ProjectLab/lab5 && python3 -I make_chessboard.py
   ```
   产物 `chessboard_8x6_24mm.png`，**A4 横向、100% 比例**打印（不要"适合页面/缩放"）。
   打印后量 8 格 = 192 mm 校验，误差明显要重打。贴在一张硬纸板/平板上。

---

## 2. 每次启动链路（顺序固定，缺一不可）

### 2.1 Windows 侧：查 WSL IP + 起 UDP 中转
```powershell
wsl -d Ubuntu-22.04 hostname -I
# 用上面查到的 IP（每次 WSL 重启会变，一般是 172.21.226.90）
python D:\ClaudeCode\projects\ProLab\scripts\udp_relay_route.py <WSL_IP> 9999 10.197.238.131 9999 42001 42002
```
中转窗口正常会刷 `[stat] camera down=... up=...`。

### 2.2 WSL 侧：起 agents + demux
```bash
bash /mnt/d/ClaudeCode/projects/ProLab/scripts/start_wsl_wifi_stack.sh
```

### 2.3 给相机模块断电、再上电
**中转或 agent 任一重启后都必须做这一步**，否则模块留着旧会话不重连。

### 2.4 验证相机帧
```bash
bash /mnt/d/ClaudeCode/projects/ProLab/scripts/wifi_check.sh /espRos/esp32camera
```
看到 `/espRos/esp32camera [sensor_msgs/msg/CompressedImage]` 且 `cam_save.py best_effort` 收帧 >0 即通。

---

## 3. lab5-1 相机接入 ＋ 标定

```bash
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=20            # 相机固件 domain 20，所有节点都要带
cd ~/ProjectLab/lab5

# ① 桥接（先不标定，确认 /image_raw 有帧）
python3 wifi_cam_bridge.py
# 另开终端：ros2 topic hz /image_raw   应约 2–4 Hz（相机原帧率，不是推理帧率）

# ② 标定拍照：每 ~3 s 换一个棋盘格角度/距离，拍满 15 张
python3 capture_calib.py --out calib_imgs --n 15 --interval 3

# ③ 算内参（RMS > 1 px 说明拍得不好，重拍）
python3 -I camera_calib.py --images calib_imgs --out camera_info.yaml
# ④ 立刻备份标定（相机一挪就作废）
cp camera_info.yaml ~/calib_backup_camera_info_$(date +%Y%m%d).yaml
```

---

## 4. lab5-2 检测部署 ＋ 三数捆记（≥60 s）

```bash
# 终端 A：带标定的桥接
python3 wifi_cam_bridge.py --ros-args -p calib:=camera_info.yaml
# 终端 B：检测（模型是官方 640 导出，input_size 要跟着改成 640）
python3 detector_node.py --ros-args -p model:=yolov8n.onnx -p input_size:=640 -p conf_th:=0.5
# 终端 C：三数捆记（跑满 60 s 以上再取数）
python3 sys_stat_logger.py --topic /detections --out three_numbers_G42.csv --period 5
```
报告里 FPS 必须三数同框：`__ FPS @ __ ℃, governor=__`。

> **模型口径说明**：课程 README 写的是 `yolo_n_320.onnx`（320 输入）。本组用 Ultralytics 官方
> `yolov8n.onnx`（640 输入），配 `--input-size 640`。后处理 `yolo_post.py` 与坐标缩放对任意输入尺寸
> 都成立，且相机只有 ~2–4 fps，640 的 CPU 推理不是瓶颈。**只要 `--model` 与 `--input-size` 一致即可。**

---

## 5. lab5-3 混淆矩阵 → 工作阈值

```bash
cd ~/ProjectLab/lab5
# ① 拍 20 场景（10 公开 + 10 自选）：摆好 → 回车拍一张，q 退出
python3 capture_scenarios.py --out scenarios --n 20

# ② 写 labels.csv（模板 labels_sample.csv 已备好，复制成 labels_G42.csv 后按实际场景改）
cp labels_sample.csv labels_G42.csv
#   labels_G42.csv 列：scenario,image,class,gt_count —— gt_count>0 表示该场景真值有此目标

# ③ 三档回放（同一批图只改 conf_th；onnxruntime 是用户级装，这里不能带 -I）
python3 conf_replay.py --images scenarios --labels labels_G42.csv \
    --model yolov8n.onnx --input-size 640 --thresholds 0.3 0.5 0.7 \
    --out confusion_matrix_G42.csv
```

**定工作阈值**：漏检（FN）不可接受 → 偏低阈值；误报（FP）不可接受 → 偏高阈值。
记下最终阈值 = ___，P/R 取舍理由写进报告。**这个数就是 lab6 的 `--conf-th` 入口门，两处必须一致。**

---

## 6. lab6 语义地图 ＋ 卷尺抽查 ＋ 过期（孪生侧 / 固定位姿）

> 实车板需要 12V 电池才有 SLAM 位姿，暂无 → 本组用**孪生侧**（固定位姿 + 合成检测注入），
> 这是 README 认可的干跑路径，产物同样有效。`fx/cx` 从 lab5 的 `camera_info.yaml` 读，`conf_th` 用 lab5 工作阈值。

```bash
cd ~/ProjectLab/lab6
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=20

# ① 站位 tf（静态，latch）+ 语义地图节点
python3 station_pose_pub.py --stations stations.yaml --station S07
python3 semantic_mapper.py --pose-source fixed --fixed-pose 1.0 2.0 0.0 \
    --fx <标定fx> --cx <标定cx> --conf-th <工作阈值> --out semantic_map_v1_G42.json

# ② 注入合成检测，验几何链（另开终端）
python3 det_inject.py --u 320 --label cup       # 正前 → 登记在机器人正前方 1.0 m
python3 det_inject.py --u 220 --label bottle    # 画面左 → bearing>0，落在 +y 一侧
python3 det_inject.py --u 320 --label cup       # 重复 cup → 应合并 n_obs=2
cat semantic_map_v1_G42.json                    # 检查 x/y/conf/last_seen/n_obs/age_s/state
```

### 6.1 卷尺抽查（先抄后量，顺序不能反）
1. **抄**：把 `semantic_map_v1_G42.json` 里各目标的估算坐标抄进 `tape_G42.csv`（列：label,measured_x,measured_y,t_measured）。
2. **量**：再用卷尺在 map 系下量真值填回 `tape_G42.csv`（t_measured 用 Unix 时间戳，晚于地图 stamp）。
   ```bash
   python3 -I tape_measure.py --map semantic_map_v1_G42.json --tape tape_G42.csv \
       --station 1.0 2.0 --r-assumed 1.0 --out error_report_G42.csv
   ```
3. 归因结论：A 距离假设（径向）｜B 方位残差（切向）｜C 定位/标定（都大），写占比与建议。

### 6.2 过期检测与《场景物品清单》
- `semantic_mapper.py` 写盘时已派生 `age_s`/`state`（stale 只标记不删除）。
- 清单：按 `label` 汇总 x/y/conf/n_obs/age_s/state，并注明 `params` 里的 conf_th/r_assumed/fx/cx。
- 过期规则表：mobile 30 s / handheld 120 s / furniture 900 s（geo.py 里 `MOBILITY`/`DEFAULT_TAU`，可论证调整）。

---

## 7. 纪律（踩过/会挂的坑）

- **标定文件备份、相机别挪**：相机一动 fx/cx 全变，lab6 方位角直接歪，卷尺抽查全线偏移。
- **三档回放只改参数不改代码**：`conf_replay` 与 `detector_node` 共用 `yolo_post.parse_and_nms`，别各写一套后处理。
- **`conf_th` lab5/lab6 两处一致**。
- **先抄后量**：抄估值再量真值，反了等于证明自己的估算。
- **代理/中转重启后模块必须断电重上电**，否则收 0 帧。
- **所有 ROS 命令带 `ROS_DOMAIN_ID=20`**；未 source `/opt/ros/humble/setup.bash` 时 rclpy/cv2/vision_msgs 全 import 失败（不代表没装）。
- 查进程别用 `pkill -f 关键字`（会误杀自己），用 `pgrep -f '进程名[.]xx'` 取 PID 再 kill。
- `onnxruntime` 是用户级安装（`~/.local`），所以 `conf_replay.py`/`detector_node.py` 用普通 `python3` 跑、**别带 `-I`**（`-I` 会排除用户 site-packages 而 import 失败）。`selfcheck_*`/`camera_calib`/`tape_measure` 只用 numpy/cv2（系统装），带 `-I` 没问题。
