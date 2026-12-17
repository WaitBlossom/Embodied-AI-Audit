#!/usr/bin/env python3
"""robot_bringup.launch.py — 一条命令起机（上位机 = 当前系统，非树莓派）

整合三项：
  1) micro-ROS Agent    : serial /dev/robot_mcu @460800  → 桥接 ESP32-S3 的 /odom /imu /cmd_vel
  2) EAI X3Pro 雷达节点 : ydlidar_ros2_driver @/dev/robot_lidar → /scan (10Hz)
  3) 静态 TF 发布器     : base_link → laser_frame（平移值须卷尺实测后回填，禁止沿用示例 0.05/0/0.12）

要点：
  * ydlidar 驱动是 **LifecycleNode**，必须自动 configure→activate 才会发布 /scan
  * TF 平移值可用参数覆盖：ros2 launch robot_bringup robot_bringup.launch.py tf_x:=0.10 tf_z:=0.15

用法：
  ros2 launch robot_bringup robot_bringup.launch.py
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (
    DeclareLaunchArgument,
    EmitEvent,
    ExecuteProcess,
    RegisterEventHandler,
)
from launch.substitutions import LaunchConfiguration
from launch.events import matches_action
from launch_ros.actions import LifecycleNode, Node

from lifecycle_msgs.msg import Transition
from launch_ros.event_handlers import OnStateTransition
from launch_ros.events.lifecycle import ChangeState


def generate_launch_description():
    pkg_share = get_package_share_directory('robot_bringup')
    x3pro_params = os.path.join(pkg_share, 'config', 'x3pro.yaml')

    # ---- 可调参数 ----
    mcu_port = LaunchConfiguration('mcu_port')       # udev 别名
    mcu_baud = LaunchConfiguration('mcu_baud')       # 与固件一致
    lidar_port = LaunchConfiguration('lidar_port')   # udev 别名

    # 静态 TF 平移值：⚠️ 必须卷尺实测安装位置后回填（此处为占位）
    tf_x = LaunchConfiguration('tf_x')   # 前
    tf_y = LaunchConfiguration('tf_y')   # 左
    tf_z = LaunchConfiguration('tf_z')   # 上（laser 相对 base_link 高度）

    # ---- 雷达：LifecycleNode（驱动要求）----
    lidar_node = LifecycleNode(
        package='ydlidar_ros2_driver',
        executable='ydlidar_ros2_driver_node',
        name='ydlidar_ros2_driver_node',
        namespace='/',
        output='screen',
        emulate_tty=True,
        parameters=[x3pro_params, {'port': lidar_port}],
    )

    # 起机后自动 configure → activate（否则不发布 /scan）
    configure_lidar = EmitEvent(
        event=ChangeState(
            lifecycle_node_matcher=matches_action(lidar_node),
            transition_id=Transition.TRANSITION_CONFIGURE,
        )
    )
    # configure 完成后（状态转为 inactive）自动 activate
    activate_after_configure = RegisterEventHandler(
        OnStateTransition(
            target_lifecycle_node=lidar_node,
            goal_state='inactive',
            entities=[
                EmitEvent(
                    event=ChangeState(
                        lifecycle_node_matcher=matches_action(lidar_node),
                        transition_id=Transition.TRANSITION_ACTIVATE,
                    )
                ),
            ],
        )
    )

    return LaunchDescription([
        # ---- 参数声明 ----
        DeclareLaunchArgument('mcu_port', default_value='/dev/robot_mcu'),
        DeclareLaunchArgument('mcu_baud', default_value='460800'),
        DeclareLaunchArgument('lidar_port', default_value='/dev/robot_lidar'),
        # 以下三个 TF 值须实测回填，此处为占位示例
        DeclareLaunchArgument('tf_x', default_value='0.00'),
        DeclareLaunchArgument('tf_y', default_value='0.00'),
        DeclareLaunchArgument('tf_z', default_value='0.00'),

        # ---- 1) micro-ROS Agent（串口别名连 ESP32-S3）----
        # 注：agent 二进制依赖 micro-ROS 运行时库，需先 source microros_ws/install/setup.bash
        #     或在启动前 export LD_LIBRARY_PATH 指向 micro_ros_msgs 库目录
        ExecuteProcess(
            cmd=[
                'micro_ros_agent', 'serial',
                '--dev', mcu_port,
                '--baudrate', mcu_baud,
                '-v4',
            ],
            output='screen',
            name='micro_ros_agent',
        ),

        # ---- 2) EAI X3Pro 雷达（LifecycleNode + 自动激活）----
        lidar_node,
        configure_lidar,
        activate_after_configure,

        # ---- 3) 静态 TF：base_link → laser_frame ----
        Node(
            package='tf2_ros',
            executable='static_transform_publisher',
            name='static_tf_base_to_laser',
            arguments=[
                '--x', tf_x, '--y', tf_y, '--z', tf_z,
                '--roll', '0', '--pitch', '0', '--yaw', '0',
                '--frame-id', 'base_link',
                '--child-frame-id', 'laser_frame',
            ],
            output='screen',
        ),
    ])
