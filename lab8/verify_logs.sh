#!/bin/bash
cd /home/lr/ProjectLab/lab8/logs || exit 1
for f in twin_success_G42.jsonl twin_reject_G42.jsonl \
         twin_reject_battery_G42.jsonl twin_reject_label_G42.jsonl \
         twin_replan1_G42.jsonl twin_replan_limit_G42.jsonl; do
  echo "== ${f} =="
  python3 - "${f}" <<'PY'
import json, sys
events = [json.loads(line)["type"]
          for line in open(sys.argv[1], encoding="utf-8") if line.strip()]
print(len(events), "->", " ".join(events))
PY
done
