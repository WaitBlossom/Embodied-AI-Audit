# 第6课实验：语义地图构建（登记链路 ＋ 卷尺抽查 ＋ 过期检测）

主题一句话：**像素是方向，不是位置。** 第5课得到的是"画面第几列有个杯子"，本课要把它变成
"地图上 (x, y) 处有个杯子，多久没见过它了"——中间隔一条四跳变换链，每一步都会引入误差。

## 文件清单

| 文件 | 作用 | 要 ROS 吗 |
|---|---|---|
| `geo.py` | **几何换算单一真源**：方位角、四跳链、误差分解、过期时间表 | 不要 |
| `semantic_mapper.py` | 语义地图节点：四跳链 ＋ 合并 ＋ 过期 → `semantic_map_v1_*.json` | 要 |
| `det_inject.py` | 孪生侧合成检测注入（无相机时验几何链） | 要 |
| `station_pose_pub.py` | 广播站位静态 tf（`map`→`base_footprint`） | 要 |
| `stations.yaml` | 站位表（map 系 x/y/yaw） | — |
| `tape_measure.py` | 卷尺抽查：误差分解成径向/切向，判 A/B/C 归因 | 不要 |
| `selfcheck_geo.py` | 几何链离线自检（符号、旋转、分解） | 不要 |
| `demo_offline.py` | 离线演练：真值↔像素反推 ＋ 正演登记，产出演示用 map/tape | 不要 |

## 环境准备

```bash
source /opt/ros/humble/setup.bash
sudo apt install ros-humble-vision-msgs ros-humble-tf2-ros
python3 -I selfcheck_geo.py      # 先证几何链自洽：18 项应全绿
python3 -I demo_offline.py       # 再跑一遍离线演练，看误差怎么被分解
```

## 四跳变换链（`geo.py`，与卷尺抽查共用同一套公式）

```
① 像素 u → 方位角      bearing = atan2(cx − u, fx)          u<cx（画面左）→ bearing>0（机器人左手侧）
② 方向 + 距离带 r       (r·cos b, r·sin b)                    r 是教学近似（按 1.0 m 记），不是激光测距
③ base → map           gx = x + r·cos(yaw + b)
                       gy = y + r·sin(yaw + b)
④ 登记/合并            同 label 且距离 ≤ merge_radius → 合并（坐标取均值、conf 取最大、刷新 last_seen、n_obs+1）
```

**入口门**：`--conf-th` 填第5课实验5-2 判定的工作阈值，低于门槛的检测根本不进图。
这一步不能省——把不可信的检测登记进地图，等于给幻觉盖章。

## 实验6-1：语义登记链路、站位登记与卷尺抽查

### 先离线演练（不接实车，建议先跑一遍）

```bash
python3 -I demo_offline.py
# 它做了两件事：把真值位置反推成像素列 u（孪生侧注入用）；按 r=1.0 m 正演登记，写出演示产物
python3 -I tape_measure.py --map semantic_map_v1_演示.json --tape tape_演示.csv \
    --station 1.00 2.00 --r-assumed 1.0 --out error_report_演示.csv
```

演示结果应当呈现**纯径向误差**（切向恒为 0.000，误差 ≈ `|真距 − 1.0|`）：
因为演示只扰动了半径这一个量。真实场景里切向也会涨起来，那部分才是标定/位姿的问题。
⚠ 演示产物文件名带"演示"二字，**不得当作实测结果填报**。

### 再上实车

```bash
# ① 站位位姿：从实车 SLAM 的 map 系读出来，填进 stations.yaml（别凭感觉填）
#    没接实车时用孪生侧固定位姿代替：--pose-source fixed --fixed-pose X Y YAW
python3 station_pose_pub.py --stations stations.yaml --station S07

# ② 语义地图节点（孪生侧：无 tf、无相机，用固定位姿）
python3 semantic_mapper.py --pose-source fixed --fixed-pose 1.0 2.0 0.0 \
    --fx 554.3 --cx 320 --conf-th 0.5 --out semantic_map_v1_组4.json

# ③ 注入合成检测，验几何链（另开终端）
python3 det_inject.py --u 320 --label cup      # 正前 → 应登记在机器人正前方 1.0 m
python3 det_inject.py --u 220 --label bottle   # 画面左 → bearing>0，应落在 +y 一侧
python3 det_inject.py --u 320 --label cup      # 重复 cup → 应合并，n_obs 变 2
cat semantic_map_v1_组4.json                   # 检查 x/y/conf/last_seen/n_obs
```

### 卷尺抽查（先抄后量）

```bash
# ① 抄：把屏幕上 semantic_map 的估算坐标抄进表
# ② 量：再用卷尺量真值（map 系），写 tape.csv（label,measured_x,measured_y,t_measured）
# 顺序反了会被估算值锚定——脚本会检查时间戳并在"先量后抄"时告警
python3 -I tape_measure.py --map semantic_map_v1_组4.json --tape tape.csv \
    --station 1.00 2.00 --r-assumed 1.0 --out error_report_组4.csv
```

误差分解（`e = 估计 − 真值`，`û` 为站位指向真值的单位向量）：

| 分量 | 计算 | 物理来源 | 预期量级 |
|---|---|---|---|
| 径向 `e_r` | `e·û` | 距离带假设 `r = 1.0 m` | `≈ |d_true − 1.0|` |
| 切向 `e_t` | `|e − e_r·û|` | 方位角残差（标定/位姿） | `≈ δθ·d_true` |

归因：**A** 距离假设（径向为主）｜**B** 方位残差（切向为主）｜**C** 定位/标定（两者都大）。

## 实验6-2：过期检测规则与《场景物品清单》导出

`semantic_mapper.py` 每次写盘都重算 `age_s = now − last_seen`，并按机动性类别判 `state`：

| 机动性 | 典型类别 | τ | 理由 |
|---|---|---|---|
| `mobile` | person | 30 s | 人走动快，坐标很快失效 |
| `handheld` | cup / bottle / backpack | 120 s | 会被拿走，但不能太灵敏 |
| `furniture` | chair / table / 冰箱 | 900 s | 基本不动，频繁判过期纯属噪声 |

过期项**不删除**，只标 `state: "stale"`——删了就再也说不清"我们曾经在哪见过它"。
`n_obs` 低且 `state` 长期 stale 的目标，才是真正该从清单里清掉的。

导出《场景物品清单》：取 `semantic_map_v1_组4.json`，按 `label` 汇总，
报 `x/y/conf/n_obs/age_s/state`，并注明 `params` 里的 `conf_th`、`r_assumed`、`fx/cx`——
换相机、动相机、改阈值之后，这张清单就作废重来。

## 纪律

- **先抄后量。** 抄估值和量真值的顺序反了，抽查就是在证明自己的估算。
- **标定文件备份、相机别挪。** 相机一动 `fx`/`cx` 变，卷尺抽查会全线出径向+切向混合误差。
- **`conf_th` 只填第5课判定的工作阈值**，两处必须一致。
- **孪生/干跑不接实车**：`semantic_mapper.py` 只写 JSON、只打印，不驱动运动。
- **过期项只标记不删除。**

## 交付物

1. `semantic_map_v1_组4.json`（5 字段 ＋ `n_obs`，附派生的 `age_s`/`state`）
2. `error_report_组4.csv` ＋ 一页误差归因结论（主要误差源是 A / B / C，占比与建议）
3. 《场景物品清单》（含导出时的 `params`）
4. 过期规则表（本组选的 τ 与理由）

## 与第7课的接口

语义地图是第7课 `get_semantic_map` 工具的数据源，也是 `navigate_to` 里 `x/y` 的合法取值来源。
第7课的指令解析若给出地图外的坐标，就属于"幻觉"，应被白名单校验拦下——那张图的可信度就来自本课的
`conf_th` 入口门与卷尺抽查结论。
