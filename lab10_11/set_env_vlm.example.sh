#!/usr/bin/env bash
# lab10_11 VLM 环境变量模板：DeepSeek（与第7课 LLM 同平台/同 key）
#
# 用法：
#   cp set_env_vlm.example.sh set_env_vlm.sh
#   chmod 600 set_env_vlm.sh
#   # 编辑 set_env_vlm.sh 填入真实 DeepSeek key（或直接 source ../lab9/set_env_vlm.sh）
#   source set_env_vlm.sh
#   [ -n "$VLM_API_KEY" ] && echo 已设置
#
# VLM 口径：VLM_MODEL=deepseek-v4-flash（已验证支持图片输入；v4-pro 不支持图片，不要用）；
# 端点 https://api.deepseek.com（OpenAI 兼容）；未设置 VLM_* 时 vlm_client 兼容 LLM_*。
# 仅验证存在，不打印值；本文件不入库（.gitignore 已排除 set_env_vlm.sh）。

export VLM_BASE_URL="https://api.deepseek.com"
export VLM_API_KEY="sk-REPLACE_ME"
export VLM_MODEL="deepseek-v4-flash"
