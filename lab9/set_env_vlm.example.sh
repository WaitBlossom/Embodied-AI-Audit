#!/usr/bin/env bash
# 第9课 VLM 环境变量模板。
#
# 用法：
#   cp set_env_vlm.example.sh set_env_vlm.sh
#   chmod 600 set_env_vlm.sh
#   # 编辑 set_env_vlm.sh，填入真实端点/密钥/模型名；不要提交该文件
#   source set_env_vlm.sh
#   [ -n "$VLM_API_KEY" ] && [ -n "$VLM_BASE_URL" ] && [ -n "$VLM_MODEL" ] && echo 已设置
#
# 只验证存在，不打印值。VLM_* 优先；未设置时 vlm_client.py 兼容第7课的 LLM_*。

export VLM_BASE_URL="https://api.example.com/v1"
export VLM_API_KEY="sk-REPLACE_ME"
export VLM_MODEL="qwen-vl-max"
