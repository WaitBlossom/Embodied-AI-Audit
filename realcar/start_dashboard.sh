#!/usr/bin/env bash
set -eo pipefail
DIR=$(cd -- "$(dirname -- "$0")" && pwd)
BUNDLE=${1:?Usage: start_dashboard.sh BUNDLE [--dry-run]}
BUNDLE=$(realpath "$BUNDLE")
shift
export MAP_PATH="$BUNDLE/map.yaml" WAYPOINTS_PATH="$BUNDLE/waypoints.yaml" SEMANTIC_MAP_PATH="$BUNDLE/semantic_map.json"
export SCAN_TOPIC=/scan_ros ODOM_TOPIC=/odom_ros POSE_TOPIC=/amcl_pose MAP_TOPIC=/map
export VLM_SOURCE=${VLM_SOURCE:-http://127.0.0.1:8080/snapshot}
export ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-20}
python3 "$DIR/mission_data.py" validate --size 2.0 --map "$MAP_PATH" --waypoints "$WAYPOINTS_PATH"
exec bash "$DIR/../lab10_11/run_dashboard.sh" --map "$MAP_PATH" --waypoints "$WAYPOINTS_PATH" --semantic-map "$SEMANTIC_MAP_PATH" "$@"
