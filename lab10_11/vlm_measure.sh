#!/usr/bin/env bash
# vlm_measure.sh —— 第9课幻觉率实测运行器（90 次调用口径：(20张×(Q1计数+Q2存在灭火器)＋5张Q3)×两配置）
# 照片：photos/01..20（本组实拍或预演截图）；真值：photos/truth.csv 先写（照片id,Q1人数,Q2灭火器,Q3问题,Q3真值）
# 运行：bash vlm_measure.sh  → logs/vlm_measure.jsonl（每行三件套＋计数器）；计数器核对＝90（课内上限 100/组）
set -u
cd "$(dirname "$0")"
[ -d photos ] || { echo "缺 photos/"; exit 1; }
run() { # 照片 问题 配置
  "$PWD/.venv/bin/python" "$PWD/vlm_client.py" --image "photos/$1" --question "$2" --config "$3" \
    >> logs/vlm_measure.jsonl || echo "FAIL $1 $2 $3" >> logs/vlm_measure.jsonl
}
for i in $(seq -w 1 20); do
  img="$i.jpg"; [ -f "photos/$img" ] || img="$i.png"
  [ -f "photos/$img" ] || { echo "缺 photos/$i"; exit 1; }
  for cfg in strict lax; do
    run "$img" "画面中有几个人" "$cfg"
    run "$img" "画面中有灭火器吗" "$cfg"
  done
done
for i in $(seq -w 1 5); do
  q=$(awk -F, -v n="$i" 'NR==n+1{print $4}' photos/truth.csv 2>/dev/null)
  img="$i.jpg"; [ -f "photos/$img" ] || img="$i.png"
  [ -n "$q" ] && { for cfg in strict lax; do run "$img" "$q" "$cfg"; done; }
done
n=$(grep -c '"answer"' logs/vlm_measure.jsonl 2>/dev/null || echo 0)
echo "完成：$n 次调用（口径 90）→ logs/vlm_measure.jsonl"
