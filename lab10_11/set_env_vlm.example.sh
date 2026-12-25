#!/usr/bin/env bash
# lab10_11 VLM 环境变量模板：千问 Qwen-VL（DashScope OpenAI 兼容端点）
#
# 用法：
#   cp set_env_vlm.example.sh set_env_vlm.sh
#   chmod 600 set_env_vlm.sh
#   # 编辑 set_env_vlm.sh 填入真实 DASHSCOPE_API_KEY；不要提交该文件（.gitignore 已排除）
#   source set_env_vlm.sh
#   [ -n "$VLM_API_KEY" ] && echo 已设置
#
# vlm_client.py 默认即千问：VLM_MODEL=qwen-vl-max
# VLM_BASE_URL=dashscope compatible-mode；仅验证存在，不打印值。

export VLM_BASE_URL="https://dashscope.aliyuncs.com/compatible-mode/v1"
export VLM_API_KEY="sk-REPLACE_ME"
export VLM_MODEL="qwen-vl-max"
