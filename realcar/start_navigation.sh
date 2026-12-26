#!/usr/bin/env bash
# Existing clock_bridge/tf_broadcaster and board agent must remain running.
set -eo pipefail
DIR=$(cd -- "$(dirname -- "$0")" && pwd)
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-20}
MAP=${1:-$DIR/maps/realcar_map_200_multiview.yaml}
MODE=${2:-localization}
case "$MODE" in localization|navigation) ;; *) echo 'mode: localization | navigation'; exit 2;; esac
python3 "$DIR/mission_data.py" check-map --size 2.0 --map "$MAP"
if ros2 node list | grep -q '/slam_toolbox'; then
  echo 'Stop slam_toolbox first; retain clock_bridge and tf_broadcaster.'; exit 1
fi
if [ "$MODE" = localization ]; then
  exec ros2 launch nav2_bringup localization_launch.py map:="$MAP" params_file:="$DIR/nav2_params_realcar.yaml" use_sim_time:=false autostart:=true use_composition:=False
else
  exec ros2 launch nav2_bringup navigation_launch.py params_file:="$DIR/nav2_params_realcar.yaml" use_sim_time:=false autostart:=true use_composition:=False
fi
