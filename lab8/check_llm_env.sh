#!/bin/bash
set +u
source /home/lr/ProjectLab/lab7/set_env.sh 2>/dev/null
for v in LLM_BASE_URL LLM_API_KEY LLM_MODEL; do
  if [ -n "${!v}" ]; then
    echo "$v=set"
  else
    echo "$v=missing"
  fi
done
