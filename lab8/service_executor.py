#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""service_executor.py —— 第8课孪生真执行链的“最后一段”：/navigate_to。

分工（不改冻结的 state_machine.py，SHA256 653f5324…）：
  TargetResolver   把 navigate_to 的 label 解析成已标定坐标；
                   解析后的调用才交给审计层和执行器（否则审计的是 0,0 占位）。
  ServiceExecutor  调用 /navigate_to（第4课或课程 sim_ops 的同名字段服务），
                   由该服务内部的 Nav2 action 真正驱动孪生/实车。
                   服务类型按运行时探测：navigate_to_interfaces/srv/NavigateTo
                   与 lesson4_msgs/srv/NavigateTo 字段一致，二者都能用。

为什么 label 优先：
  第7课 waypoints.yaml 的 pose 仍是建图前的 0.0 占位，模型按世界状态会输出
  navigate_to(x=0,y=0,label=W1_door)。真执行链必须用 label 查“已标定表”，
  不能把 0,0 当成目标；审计也必须在解析后的坐标上做。

ROS 依赖全部延迟导入：没有 source 工作空间时，import 本模块不会报错。
"""

import importlib
import sys
import time
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
LAB7 = HERE.parent / "lab7"
if str(LAB7) not in sys.path:
    sys.path.insert(0, str(LAB7))

from tools import ToolCall  # noqa: E402

from state_machine import ExecResult  # noqa: E402


# ---------------------------------------------------------------------------
# ROS 生命周期：整个进程只 init 一次，最后一个使用者负责 shutdown
# ---------------------------------------------------------------------------
_ROS = {"rclpy": None, "owns_init": False}


def ensure_ros():
    """确保 rclpy 已初始化；返回 rclpy 模块。可被多个组件重复调用。"""
    import rclpy
    if not rclpy.ok():
        rclpy.init()
        _ROS["owns_init"] = True
    _ROS["rclpy"] = rclpy
    return rclpy


def shutdown_ros_if_owner():
    """仅当本进程自己 init 过 rclpy 时才 shutdown，避免误关教师栈的 context。"""
    rclpy = _ROS.get("rclpy")
    if rclpy is not None and _ROS.get("owns_init") and rclpy.ok():
        rclpy.shutdown()
    _ROS["owns_init"] = False


# ---------------------------------------------------------------------------
# label -> 已标定坐标
# ---------------------------------------------------------------------------
class TargetResolver:
    """把模型给的 label 解析成孪生地图里的真实坐标。

    解析优先级：
      1. waypoints_twin.yaml 里的 id（label 是命名点位）
      2. 语义地图里的 label（label 是语义物体）
      3. 两者都没有：保留模型给的 x/y，让审计规则②/③去拒绝
    命名点位还带 yaw；语义物体没有 yaw，默认 0.0。
    """

    def __init__(self, waypoints_path=None, semantic_map_path=None,
                 semantic_state=None):
        self.waypoints = {}
        self.adjacency = []
        self.default_position = ""
        if waypoints_path:
            # 不用 tools.load_waypoints 的静默回退：标定表写坏了必须当场报错，
            # 不能悄悄退回“只有 W1 有坐标、其余全 0”的内置副本。
            data = yaml.safe_load(Path(waypoints_path).read_text(encoding="utf-8"))
            if not isinstance(data, dict) or \
                    not isinstance(data.get("waypoints"), list) or \
                    not data["waypoints"]:
                raise ValueError(
                    f"{waypoints_path} 缺少非空 waypoints 列表")
            self.adjacency = data.get("adjacency") or []
            self.default_position = data.get("default_position") or ""
            for w in data["waypoints"]:
                wid = w.get("id")
                if not wid:
                    raise ValueError(f"{waypoints_path} 有点位缺少 id")
                pose = w.get("pose")
                if not isinstance(pose, dict) or "x" not in pose or "y" not in pose:
                    raise ValueError(
                        f"{waypoints_path} 的 {wid} 缺少 pose.x/pose.y；"
                        "标定表每点都必须有坐标")
                self.waypoints[wid] = {
                    "x": float(pose["x"]),
                    "y": float(pose["y"]),
                    "yaw": float(pose.get("yaw", 0.0)),
                }

        self.semantic = {}
        if semantic_state is not None:
            self._load_semantic_state(semantic_state)
        elif semantic_map_path:
            from semantic_state import SemanticState
            self._load_semantic_state(
                SemanticState.from_file(semantic_map_path, clock="now"))

    def _load_semantic_state(self, sm):
        for label in sm.labels():
            pos = sm.position(label)
            if pos is not None:
                self.semantic[label] = {"x": float(pos[0]), "y": float(pos[1]),
                                        "yaw": 0.0}

    def resolve_tool_call(self, call):
        """返回解析后的新 ToolCall；非 navigate_to 原样返回。"""
        if getattr(call, "name", None) != "navigate_to":
            return call
        args = dict(getattr(call, "arguments", {}) or {})
        label = args.get("label")
        pose = None
        if label is not None:
            pose = self.waypoints.get(label) or self.semantic.get(label)
        if pose is None:
            # 没有 label 或 label 未知：不替模型改坐标，交给审计拒绝。
            return ToolCall(call.name, args)
        args["x"] = float(pose["x"])
        args["y"] = float(pose["y"])
        return ToolCall(call.name, args)

    def theta_for(self, call):
        """取服务请求里的 theta：命名点位用标定 yaw，其余用 0.0。"""
        args = getattr(call, "arguments", {}) or {}
        label = args.get("label")
        pose = self.waypoints.get(label) if label is not None else None
        if pose is not None:
            return float(pose.get("yaw", 0.0))
        try:
            return float(args.get("theta", 0.0))
        except (TypeError, ValueError):
            return 0.0

    def all_zero_poses(self):
        """8 个点位是否仍是 0,0 占位。用于阻止“真执行到原点”的误录。"""
        if not self.waypoints:
            return False
        return all(abs(p["x"]) < 1e-9 and abs(p["y"]) < 1e-9
                   for p in self.waypoints.values())


# ---------------------------------------------------------------------------
# /navigate_to 执行器
# ---------------------------------------------------------------------------
class ServiceExecutor:
    """把审计通过的 navigate_to 送到第4课服务，等待其 Nav2 结果。

    返回值 ExecResult.ok 只在服务返回 SUCCEEDED 时为 True；
    FAILED / TIMEOUT 都会触发状态机的重规划分支。
    """

    def __init__(self, resolver, service_name="/navigate_to",
                 timeout_s=90.0, fail_first=False, fail_always=False,
                 spin_timeout_s=5.0):
        self.resolver = resolver
        self.service_name = service_name
        self.timeout_s = float(timeout_s)
        self.spin_timeout_s = float(spin_timeout_s)
        self.fail_first = fail_first
        self.fail_always = fail_always
        self.n = 0
        self._rclpy = None
        self._node = None
        self._client = None
        self._srv = None

    # 同一份字段契约在课程环境里有两个包名；按实际在线的类型动态导入。
    _KNOWN_SRV_TYPES = (
        "navigate_to_interfaces/srv/NavigateTo",
        "lesson4_msgs/srv/NavigateTo",
    )

    @staticmethod
    def _import_srv(type_name):
        pkg, kind, name = type_name.split("/")
        if kind != "srv":
            raise ValueError(f"不是服务类型：{type_name}")
        module = importlib.import_module(f"{pkg}.srv")
        return getattr(module, name)

    def _detect_srv_type(self):
        """探测 <service_name> 当前注册的类型名。

        重规划前服务可能刚重启，因此先给发现留 spin_timeout_s 的窗口；
        已知包名优先，其它以 /srv/NavigateTo 结尾的同名字段类型也接受。
        """
        deadline = time.time() + self.spin_timeout_s
        seen = []
        while True:
            seen = [t for name, types
                    in self._node.get_service_names_and_types()
                    if name == self.service_name for t in types]
            if seen or time.time() >= deadline:
                break
            self._rclpy.spin_once(self._node, timeout_sec=0.1)
        for preferred in self._KNOWN_SRV_TYPES:
            if preferred in seen:
                return preferred
        for type_name in seen:
            if type_name.endswith("/srv/NavigateTo"):
                return type_name
        raise RuntimeError(
            f"服务 {self.service_name} 在 {self.spin_timeout_s:.0f}s 内不可用"
            f"（已发现类型：{seen or '无'}）。\n"
            "检查：ros2 service list | grep navigate_to\n"
            "启动：ros2 run navigate_to_service navigate_to_service\n"
            "  或：python3 ~/sim_ops/navigate_to_server.py --budget 60")

    def _ensure_client(self):
        if self._node is not None:
            return
        rclpy = ensure_ros()
        self._rclpy = rclpy
        self._node = rclpy.create_node("lab8_service_executor")
        try:
            type_name = self._detect_srv_type()
            NavigateTo = self._import_srv(type_name)
        except Exception:
            self._drop_node()
            raise
        self._srv = NavigateTo
        self._client = self._node.create_client(NavigateTo, self.service_name)
        if not self._client.wait_for_service(timeout_sec=self.spin_timeout_s):
            # 清掉半成品节点，后续重规划还能重新探测。
            self._drop_node()
            raise RuntimeError(
                f"服务 {self.service_name}（{type_name}）在 "
                f"{self.spin_timeout_s:.0f}s 内不可用。\n"
                "检查：ros2 service list | grep navigate_to")

    def _drop_node(self):
        try:
            if self._node is not None:
                self._node.destroy_node()
        finally:
            self._node = None
            self._client = None

    def preflight(self):
        """显式检查服务是否在线；失败时抛出带修复命令的 RuntimeError。"""
        self._ensure_client()
        return True

    def execute(self, call):
        self.n += 1

        # 注入失败：不碰服务、不动机器人，只驱动状态机的重规划分支。
        if self.fail_always:
            return ExecResult(False, "注入失败：永久不可行（演示重规划超限）", call)
        if self.fail_first and self.n == 1:
            return ExecResult(False, "注入失败：第一发（演示一次重规划）", call)

        if getattr(call, "name", None) != "navigate_to":
            # 第8课真执行链只执行导航；say/stop 等不驱动底盘，记为旁路成功。
            return ExecResult(True, f"旁路：{call.name} 不驱动底盘", call)

        resolved = self.resolver.resolve_tool_call(call)
        # 把解析后的坐标写回原调用：冻结的状态机在 execute 之后才记 exec 事件，
        # 这样 plan_events 里留下的是真正下发的坐标，而不是模型给的 0,0。
        try:
            call.arguments = dict(resolved.arguments)
        except AttributeError:
            pass
        x = float(resolved.arguments.get("x"))
        y = float(resolved.arguments.get("y"))
        theta = self.resolver.theta_for(resolved)

        try:
            self._ensure_client()
        except RuntimeError as e:
            # 让状态机走重规划/超限出口，而不是整进程崩掉。
            return ExecResult(False, f"服务不可用：{e}", call)
        req = self._srv.Request()
        req.x = x
        req.y = y
        req.theta = theta
        started = time.time()
        future = self._client.call_async(req)
        self._rclpy.spin_until_future_complete(
            self._node, future, timeout_sec=self.timeout_s)

        if not future.done():
            try:
                future.cancel()
            except Exception:  # noqa: BLE001
                pass
            return ExecResult(
                False,
                f"服务调用超时 {self.timeout_s:.0f}s（未返回）"
                f"｜目标=({x:.2f},{y:.2f},yaw={theta:.2f})", call)
        try:
            resp = future.result()
        except Exception as e:  # noqa: BLE001
            return ExecResult(False, f"服务调用异常：{e}", call)

        elapsed = getattr(resp, "elapsed", time.time() - started)
        ok = str(getattr(resp, "result", "")).startswith("SUCCEEDED")
        detail = (f"{resp.result}｜{resp.reason}｜elapsed={elapsed:.2f}s"
                  f"｜目标=({x:.2f},{y:.2f},yaw={theta:.2f})")
        return ExecResult(ok, detail, call)

    def close(self):
        if self._node is not None:
            try:
                self._node.destroy_node()
            finally:
                self._node = None
                self._client = None
