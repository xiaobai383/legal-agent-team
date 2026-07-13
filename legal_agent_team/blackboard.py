"""
共享黑板模块 — 多 Agent 指令同步机制
提供版本号追踪、乐观锁、权限校验的共享数据存储，用于团队内 Agent 间的信息同步。
"""

import json
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from agno.run import RunContext
from agno.tools.function import Function


# ============================================
# 角色权限配置
# ============================================

ROLE_PERMISSIONS: Dict[str, Dict[str, List[str]]] = {
    "researcher":  {"write": ["research", "shared_context"], "read": ["*"]},
    "analyst":     {"write": ["analysis", "shared_context"], "read": ["*"]},
    "strategist":  {"write": ["strategy", "shared_context"], "read": ["*"]},
    "team_lead":   {"write": ["*"],                          "read": ["*"]},
}

ROLE_VIEW_SCOPES: Dict[str, List[str]] = {
    "researcher":  ["research"],
    "analyst":     ["research", "analysis"],
    "strategist":  ["research", "analysis", "strategy"],
    "team_lead":   ["*"],
}

# 写入操作的全局锁，保证原子性
_write_lock = threading.Lock()

# 哨兵对象，表示路径不存在
_SENTINEL = object()

# 全局单例黑板 — 绕过 Agno session_state 副本问题
_global_blackboard: Optional[Dict] = None


# ============================================
# 黑板初始化
# ============================================

def _init_blackboard(run_context: Optional[RunContext] = None) -> Dict:
    """获取黑板实例。优先使用全局单例，确保跨工具调用持久化。"""
    global _global_blackboard

    # 使用全局单例（绕过 Agno 的 session_state 副本问题）
    if _global_blackboard is None:
        _global_blackboard = {
            "version": 0,
            "data": {},
            "changelog": [],
        }

    # 同步到 session_state（如果可用）
    if run_context is not None and run_context.session_state is not None:
        run_context.session_state["blackboard"] = _global_blackboard

    return _global_blackboard


def reset_blackboard() -> None:
    """重置全局黑板（用于测试或新会话）。"""
    global _global_blackboard
    _global_blackboard = None


# ============================================
# 路径解析工具
# ============================================

def _resolve_path(data: dict, key: str) -> Any:
    """按点号路径读取值，不存在返回 _SENTINEL。"""
    parts = key.split(".")
    current = data
    for part in parts:
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return _SENTINEL
    return current


def _set_path(data: dict, key: str, value: Any) -> None:
    """按点号路径写入值，自动创建中间 dict。"""
    parts = key.split(".")
    target = data
    for part in parts[:-1]:
        if part not in target:
            target[part] = {}
        target = target[part]
    target[parts[-1]] = value


def _list_keys(data: dict, prefix: str = "") -> List[str]:
    """递归列出所有点号路径键。"""
    keys: List[str] = []
    for k, v in data.items():
        full_key = f"{prefix}.{k}" if prefix else k
        keys.append(full_key)
        if isinstance(v, dict):
            keys.extend(_list_keys(v, full_key))
    return keys


# ============================================
# 权限校验
# ============================================

def _check_write_permission(author: str, key: str) -> Optional[str]:
    """校验写入权限。返回 None=通过, str=错误信息。"""
    perms = ROLE_PERMISSIONS.get(author, {"write": [], "read": []})
    top_namespace = key.split(".")[0]
    allowed = perms["write"]
    if "*" not in allowed and top_namespace not in allowed:
        return (
            f"权限拒绝: {author} 无权写入 '{key}'。"
            f"你只能写入: {allowed}"
        )
    return None


# ============================================
# 按角色生成精简上下文
# ============================================

def get_blackboard_for_context(session_state: Dict, author: str) -> str:
    """按角色生成精简的黑板上下文 (不含 changelog)。"""
    bb = session_state.get("blackboard", {})
    scopes = ROLE_VIEW_SCOPES.get(author, [])
    version = bb.get("version", 0)

    if "*" in scopes:
        filtered_data = bb.get("data", {})
    else:
        filtered_data = {}
        for scope in scopes:
            if scope in bb.get("data", {}):
                filtered_data[scope] = bb["data"][scope]

    return json.dumps({
        "version": version,
        "data": filtered_data,
    }, ensure_ascii=False, indent=2)


# ============================================
# 工具函数: read
# ============================================

def read_blackboard(run_context: RunContext, key: str = "") -> str:
    """读取黑板数据。key 为空时返回全部数据。

    Args:
        key: 点号路径，如 "research.key_laws"。留空返回全部。

    Returns:
        JSON 字符串，包含 version 和请求的数据。
    """
    bb = _init_blackboard(run_context)

    if not key:
        return json.dumps({
            "version": bb["version"],
            "data": bb["data"],
        }, ensure_ascii=False, indent=2)

    val = _resolve_path(bb["data"], key)
    if val is _SENTINEL:
        return json.dumps({
            "error": f"Key '{key}' not found",
            "available_keys": _list_keys(bb["data"]),
            "version": bb["version"],
        }, ensure_ascii=False, indent=2)

    return json.dumps({
        "key": key,
        "value": val,
        "version": bb["version"],
    }, ensure_ascii=False, indent=2)


# ============================================
# 工具函数: write (带乐观锁 + 权限校验)
# ============================================

def write_blackboard(
    run_context: RunContext,
    key: str,
    value: Any,
    expected_version: Optional[int] = None,
    author: str = "unknown",
) -> str:
    """写入黑板数据。expected_version 用于乐观锁校验。

    Args:
        key: 点号路径，如 "research.key_laws"
        value: JSON 可序列化的任意值
        expected_version: 读取时的版本号。如果不传，使用当前版本（跳过乐观锁校验）
        author: 写入者标识 (由工具工厂自动注入，无需手动传入)

    Returns:
        成功: {"status": "success", "version": N}
        权限拒绝: {"error": "permission_denied", ...}
        版本冲突: {"error": "version_conflict", "expected", "actual", "latest_data"}
    """
    # ── 权限校验 ──
    perm_error = _check_write_permission(author, key)
    if perm_error:
        return json.dumps({
            "error": "permission_denied",
            "message": perm_error,
        }, ensure_ascii=False, indent=2)

    with _write_lock:  # 原子操作
        bb = _init_blackboard(run_context)

        # ── 乐观锁校验 ──
        if expected_version is not None and bb["version"] != expected_version:
            return json.dumps({
                "error": "version_conflict",
                "expected": expected_version,
                "actual": bb["version"],
                "latest_data": bb["data"],
                "message": (
                    f"版本冲突: 期望 v{expected_version}, 实际 v{bb['version']}。"
                    "黑板已被其他 Agent 更新，请用 read_blackboard 重新读取后再写入。"
                ),
            }, ensure_ascii=False, indent=2)

        # ── 原子写入: 数据 + 版本 + changelog ──
        old_value = _resolve_path(bb["data"], key)
        if old_value is _SENTINEL:
            old_value = None

        _set_path(bb["data"], key, value)
        bb["version"] += 1

        bb["changelog"].append({
            "version": bb["version"],
            "key": key,
            "old_value": old_value,
            "new_value": value,
            "author": author,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })

    # _write_lock 释放后才返回
    return json.dumps({
        "status": "success",
        "key": key,
        "version": bb["version"],
        "message": f"黑板已更新至版本 {bb['version']}",
    }, ensure_ascii=False, indent=2)


# ============================================
# 工具函数: list_keys / changelog
# ============================================

def list_blackboard_keys(run_context: RunContext) -> str:
    """列出黑板上所有存储的键。

    Returns:
        JSON 字符串，包含 version、keys 列表、total_entries。
    """
    bb = _init_blackboard(run_context)
    return json.dumps({
        "version": bb["version"],
        "keys": _list_keys(bb["data"]),
        "total_entries": len(bb["changelog"]),
    }, ensure_ascii=False, indent=2)


def get_blackboard_changelog(run_context: RunContext, last_n: int = 10) -> str:
    """查看最近的黑板变更记录。

    Args:
        last_n: 返回最近 N 条变更记录，默认 10。

    Returns:
        JSON 字符串，包含 version 和 recent_changes 列表。
    """
    bb = _init_blackboard(run_context)
    return json.dumps({
        "version": bb["version"],
        "recent_changes": bb["changelog"][-last_n:],
    }, ensure_ascii=False, indent=2)


# ============================================
# 工具工厂
# ============================================

def create_blackboard_tools(author: str) -> List[Function]:
    """为指定角色创建黑板工具集。

    Args:
        author: 角色标识，决定写入权限和上下文范围。
                可选值: "researcher", "analyst", "strategist", "team_lead"

    Returns:
        包含 4 个 Function 对象的列表，可直接传入 Agent(tools=[...])
    """

    # 使用闭包而非 partial，Agno 可以正确解析参数签名
    def _read_blackboard_tool(run_context: RunContext, key: str = "") -> str:
        """读取共享黑板上的数据。key 为空时返回全部数据。"""
        return read_blackboard(run_context, key)

    def _write_blackboard_tool(run_context: RunContext, key: str, value: str, expected_version: Optional[int] = None) -> str:
        """向共享黑板写入数据。value 应为 JSON 字符串或纯文本。"""
        # 尝试解析 value 为 JSON 对象
        parsed_value = value
        if isinstance(value, str):
            try:
                parsed_value = json.loads(value)
            except (json.JSONDecodeError, TypeError):
                parsed_value = value  # 保持原样
        return write_blackboard(run_context, key, parsed_value, expected_version, author)

    def _list_blackboard_keys_tool(run_context: RunContext) -> str:
        """列出黑板上所有存储的键。"""
        return list_blackboard_keys(run_context)

    def _get_blackboard_changelog_tool(run_context: RunContext, last_n: int = 10) -> str:
        """查看最近的黑板变更记录。"""
        return get_blackboard_changelog(run_context, last_n)

    return [
        Function(
            name="read_blackboard",
            description=(
                "读取共享黑板上的数据。传入 key 读取特定数据，不传 key 读取全部。"
                "所有团队成员共享此黑板用于协作。读取后记录返回的 version 号，写入时需要用到。"
            ),
            entrypoint=_read_blackboard_tool,
            instructions=(
                "黑板是团队共享的数据存储，用于 Agent 间信息同步。\n"
                "用它来读取其他 Agent 的研究发现和分析结果。\n"
                "读取返回的 version 号是写入时必须传入的 expected_version 参数。"
            ),
            add_instructions=True,
        ),
        Function(
            name="write_blackboard",
            description=(
                "向共享黑板写入数据。参数: key(路径), value(数据), expected_version(版本号,可选)。"
                "建议先用 read_blackboard 获取 version 后传入 expected_version 以启用乐观锁。"
                "如果不传 expected_version，将直接写入（跳过版本校验）。"
                "写入成功后版本号自动 +1。"
            ),
            entrypoint=_write_blackboard_tool,
            instructions=(
                "写入前建议先 read_blackboard 获取当前 version，"
                "然后将该版本号作为 expected_version 传入。\n"
                "你只能写入自己权限范围内的路径，越权会被拒绝。\n"
                "如果收到 version_conflict，用返回的 latest_data 重新决策后重试。\n"
                "如果收到 permission_denied，改为写入你有权限的路径。"
            ),
            add_instructions=True,
        ),
        Function(
            name="list_blackboard_keys",
            description="列出黑板上当前所有存储的键（以点号路径形式）。",
            entrypoint=_list_blackboard_keys_tool,
        ),
        Function(
            name="get_blackboard_changelog",
            description="查看黑板的最近变更历史，了解谁在什么时候改了什么。默认返回最近 10 条。",
            entrypoint=_get_blackboard_changelog_tool,
        ),
    ]
