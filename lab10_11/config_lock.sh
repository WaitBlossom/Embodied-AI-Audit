#!/usr/bin/env bash
# config_lock.sh —— 三块配置固化（T11 P19/P20）：sha256＋日期锁版本号，赛前只跑不改、可回退
# 用法：bash config_lock.sh [标签]     # 默认输出 final/config_lock/锁定_<日期>_<标签或hash>/
# 不含密钥；回退＝用备份目录覆盖原文件＋重跑冒烟（见《配置固化清单》回退方法列）
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
STAGE3="$(cd "$HERE/.." && pwd)"
TAG="${1:-}"
OUT="$HERE/config_lock/锁定_$(date +%Y%m%d_%H%M%S)${TAG:+_$TAG}"
mkdir -p "$OUT" || exit 1

# 三块配置（本组实际文件映射，2026-12-17 口径；路径改动须同步本清单与契约表）
declare -a FILES=(
  # 认知层：提示词＋审计规则＋阈值表
  "$STAGE3/task7_loadLLM/llm_planner.py"
  "$STAGE3/task7_loadLLM/schemas.py"
  "$STAGE3/task8/plan_auditor.py"
  "$STAGE3/task8/规则溯源表_第8课.md"
  "$STAGE3/task6_semanticmap/过期检测规则表.md"
  # 计算层：Nav2 参数＋检测阈值
  "$STAGE3/task4_nav2_finddisable/config/nav2_params_sim.yaml"
  "$HOME/sim_ops/nav2_params_sim.yaml"
  "$STAGE3/task5_camera/工作阈值与帧率记录.md"
  # 审计台：桥＋看板＋客户端库（2026-12-24 起位于 final/dashboard/）
  "$HERE/dashboard/web_bridge.py"
  "$HERE/dashboard/dashboard.html"
  "$HERE/dashboard/socket.io.min.js"
)
for f in "${FILES[@]}"; do
  if [ -f "$f" ]; then
    cp -p "$f" "$OUT/" || { echo "备份失败：$f"; exit 1; }
    echo "备份: $f"
  else
    echo "⚠️ 缺失（跳过）: $f"
  fi
done
cd "$OUT" || exit 1
find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 -r sha256sum > SHA256SUMS
echo "---- 校验 ----"
sha256sum -c SHA256SUMS
echo "---- 版本号（哈希＋日期）----"
sha256sum SHA256SUMS
echo "锁定目录：$OUT"
echo "回退方法：cp $OUT/<文件> 原路径 ＋ 重跑冒烟用例集（正常1＋边界1＋异常≥3）并重新锁定"
