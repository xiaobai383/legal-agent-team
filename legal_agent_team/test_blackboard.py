"""
共享黑板模块单元测试
"""

import json
import pytest
from dataclasses import dataclass
from typing import Any, Dict, Optional

# 模拟 RunContext 用于测试
@dataclass
class MockRunContext:
    run_id: str = "test-run-001"
    session_id: str = "test-session-001"
    user_id: Optional[str] = None
    session_state: Optional[Dict[str, Any]] = None


# 导入被测模块
from blackboard import (
    _init_blackboard,
    _resolve_path,
    _set_path,
    _list_keys,
    _check_write_permission,
    _SENTINEL,
    get_blackboard_for_context,
    read_blackboard,
    write_blackboard,
    list_blackboard_keys,
    get_blackboard_changelog,
    create_blackboard_tools,
    reset_blackboard,
)


# 每个测试前重置黑板
@pytest.fixture(autouse=True)
def reset_bb():
    reset_blackboard()
    yield
    reset_blackboard()


# ============================================
# 基础读写测试
# ============================================

class TestBasicReadWrite:
    """基础读写功能"""

    def test_read_empty_blackboard(self):
        """读取空黑板返回空数据和 version=0"""
        ctx = MockRunContext()
        result = json.loads(read_blackboard(ctx))
        assert result["version"] == 0
        assert result["data"] == {}

    def test_write_and_read(self):
        """写入后能正确读取"""
        ctx = MockRunContext()
        # 先读取获取 version
        read_result = json.loads(read_blackboard(ctx))
        version = read_result["version"]

        # 写入
        write_result = json.loads(write_blackboard(
            ctx, key="research.key_laws", value=["民法典第502条"],
            expected_version=version, author="researcher"
        ))
        assert write_result["status"] == "success"
        assert write_result["version"] == 1

        # 再次读取验证
        read_result = json.loads(read_blackboard(ctx, key="research.key_laws"))
        assert read_result["value"] == ["民法典第502条"]
        assert read_result["version"] == 1

    def test_version_increment(self):
        """每次写入版本号 +1"""
        ctx = MockRunContext()

        for i in range(5):
            read_result = json.loads(read_blackboard(ctx))
            write_result = json.loads(write_blackboard(
                ctx, key=f"research.item_{i}", value=f"value_{i}",
                expected_version=read_result["version"], author="researcher"
            ))
            assert write_result["version"] == i + 1

        final = json.loads(read_blackboard(ctx))
        assert final["version"] == 5

    def test_nested_path_write_read(self):
        """点号路径读写正确"""
        ctx = MockRunContext()

        # 写入嵌套路径
        read_result = json.loads(read_blackboard(ctx))
        write_blackboard(
            ctx, key="research.cases.landmark_2024", value={"title": "经典案例"},
            expected_version=read_result["version"], author="researcher"
        )

        # 读取验证
        result = json.loads(read_blackboard(ctx, key="research.cases.landmark_2024"))
        assert result["value"] == {"title": "经典案例"}

    def test_missing_key_error(self):
        """读取不存在的 key 返回友好错误"""
        ctx = MockRunContext()
        result = json.loads(read_blackboard(ctx, key="nonexistent.key"))
        assert "error" in result
        assert "not found" in result["error"]
        assert "available_keys" in result


# ============================================
# 乐观锁测试
# ============================================

class TestOptimisticLock:
    """乐观锁机制"""

    def test_optimistic_lock_success(self):
        """expected_version == 当前版本 → 写入成功"""
        ctx = MockRunContext()
        result = json.loads(write_blackboard(
            ctx, key="research.test", value="data",
            expected_version=0, author="researcher"
        ))
        assert result["status"] == "success"

    def test_optimistic_lock_conflict(self):
        """expected_version != 当前版本 → version_conflict"""
        ctx = MockRunContext()

        # 第一次写入成功
        write_blackboard(
            ctx, key="research.test", value="first",
            expected_version=0, author="researcher"
        )

        # 用旧版本号写入 → 冲突
        result = json.loads(write_blackboard(
            ctx, key="research.test", value="second",
            expected_version=0, author="researcher"  # 期望 v0，但实际已是 v1
        ))
        assert result["error"] == "version_conflict"
        assert result["expected"] == 0
        assert result["actual"] == 1
        assert "latest_data" in result

    def test_optimistic_lock_retry(self):
        """冲突后用返回的 latest_data 重新决策，再次写入成功"""
        ctx = MockRunContext()

        # 第一次写入
        write_blackboard(
            ctx, key="research.key_laws", value=["法条A"],
            expected_version=0, author="researcher"
        )

        # 模拟冲突
        conflict_result = json.loads(write_blackboard(
            ctx, key="analysis.risk", value=["风险1"],
            expected_version=0, author="analyst"  # 旧版本
        ))
        assert conflict_result["error"] == "version_conflict"

        # 用返回的 actual 版本重试
        actual_version = conflict_result["actual"]
        retry_result = json.loads(write_blackboard(
            ctx, key="analysis.risk", value=["风险1"],
            expected_version=actual_version, author="analyst"
        ))
        assert retry_result["status"] == "success"

    def test_version_conflict_returns_latest_data(self):
        """冲突响应中包含最新数据"""
        ctx = MockRunContext()

        write_blackboard(
            ctx, key="research.data", value="important_findings",
            expected_version=0, author="researcher"
        )

        result = json.loads(write_blackboard(
            ctx, key="research.data", value="overwritten",
            expected_version=0, author="researcher"
        ))
        assert result["error"] == "version_conflict"
        assert result["latest_data"]["research"]["data"] == "important_findings"


# ============================================
# 权限校验测试
# ============================================

class TestPermissions:
    """写入权限校验"""

    def test_researcher_can_write_research(self):
        """researcher 写入 research.* → 成功"""
        ctx = MockRunContext()
        result = json.loads(write_blackboard(
            ctx, key="research.key_laws", value=["test"],
            expected_version=0, author="researcher"
        ))
        assert result["status"] == "success"

    def test_researcher_cannot_write_analysis(self):
        """researcher 写入 analysis.* → permission_denied"""
        ctx = MockRunContext()
        result = json.loads(write_blackboard(
            ctx, key="analysis.risk_clauses", value=["test"],
            expected_version=0, author="researcher"
        ))
        assert result["error"] == "permission_denied"
        assert "researcher" in result["message"]
        assert "analysis" in result["message"]

    def test_analyst_can_write_analysis(self):
        """analyst 写入 analysis.* → 成功"""
        ctx = MockRunContext()
        result = json.loads(write_blackboard(
            ctx, key="analysis.risk_clauses", value=["test"],
            expected_version=0, author="analyst"
        ))
        assert result["status"] == "success"

    def test_analyst_cannot_write_strategy(self):
        """analyst 写入 strategy.* → permission_denied"""
        ctx = MockRunContext()
        result = json.loads(write_blackboard(
            ctx, key="strategy.recommendations", value=["test"],
            expected_version=0, author="analyst"
        ))
        assert result["error"] == "permission_denied"

    def test_strategist_can_write_strategy(self):
        """strategist 写入 strategy.* → 成功"""
        ctx = MockRunContext()
        result = json.loads(write_blackboard(
            ctx, key="strategy.recommendations", value=["test"],
            expected_version=0, author="strategist"
        ))
        assert result["status"] == "success"

    def test_strategist_cannot_write_research(self):
        """strategist 写入 research.* → permission_denied"""
        ctx = MockRunContext()
        result = json.loads(write_blackboard(
            ctx, key="research.key_laws", value=["test"],
            expected_version=0, author="strategist"
        ))
        assert result["error"] == "permission_denied"

    def test_shared_context_writable_by_all(self):
        """任何角色写入 shared_context.* → 成功"""
        for author in ["researcher", "analyst", "strategist"]:
            ctx = MockRunContext()
            current_version = json.loads(read_blackboard(ctx))["version"]
            result = json.loads(write_blackboard(
                ctx, key=f"shared_context.doc_{author}", value="买卖合同",
                expected_version=current_version, author=author
            ))
            assert result["status"] == "success", f"{author} should be able to write shared_context"

    def test_team_lead_can_write_anything(self):
        """team_lead 写入任意路径 → 成功"""
        for key in ["research.data", "analysis.data", "strategy.data", "shared_context.data"]:
            ctx = MockRunContext()
            current_version = json.loads(read_blackboard(ctx))["version"]
            result = json.loads(write_blackboard(
                ctx, key=key, value="test",
                expected_version=current_version, author="team_lead"
            ))
            assert result["status"] == "success", f"team_lead should be able to write {key}"


# ============================================
# 原子性测试
# ============================================

class TestAtomicity:
    """写入操作原子性"""

    def test_write_atomicity(self):
        """写入操作中数据+版本+changelog 三者一致"""
        ctx = MockRunContext()

        write_blackboard(
            ctx, key="research.findings", value="重要发现",
            expected_version=0, author="researcher"
        )

        # 验证数据
        read_result = json.loads(read_blackboard(ctx, key="research.findings"))
        assert read_result["value"] == "重要发现"
        assert read_result["version"] == 1

        # 验证 changelog
        changelog_result = json.loads(get_blackboard_changelog(ctx))
        assert len(changelog_result["recent_changes"]) == 1
        assert changelog_result["recent_changes"][0]["version"] == 1
        assert changelog_result["recent_changes"][0]["key"] == "research.findings"
        assert changelog_result["recent_changes"][0]["author"] == "researcher"


# ============================================
# 上下文注入测试
# ============================================

class TestContextInjection:
    """按角色选择性上下文注入"""

    def test_researcher_context_scope(self):
        """researcher 的上下文只包含 research 模块"""
        session_state = {
            "blackboard": {
                "version": 3,
                "data": {
                    "research": {"key_laws": ["法条A"]},
                    "analysis": {"risk_clauses": ["风险1"]},
                    "strategy": {"recommendations": ["建议1"]},
                },
                "changelog": [{"version": 1}, {"version": 2}, {"version": 3}],
            }
        }
        context = json.loads(get_blackboard_for_context(session_state, "researcher"))
        assert "research" in context["data"]
        assert "analysis" not in context["data"]
        assert "strategy" not in context["data"]

    def test_analyst_context_scope(self):
        """analyst 的上下文包含 research + analysis 模块"""
        session_state = {
            "blackboard": {
                "version": 3,
                "data": {
                    "research": {"key_laws": ["法条A"]},
                    "analysis": {"risk_clauses": ["风险1"]},
                    "strategy": {"recommendations": ["建议1"]},
                },
                "changelog": [],
            }
        }
        context = json.loads(get_blackboard_for_context(session_state, "analyst"))
        assert "research" in context["data"]
        assert "analysis" in context["data"]
        assert "strategy" not in context["data"]

    def test_strategist_context_scope(self):
        """strategist 的上下文包含 research + analysis + strategy"""
        session_state = {
            "blackboard": {
                "version": 3,
                "data": {
                    "research": {"key_laws": ["法条A"]},
                    "analysis": {"risk_clauses": ["风险1"]},
                    "strategy": {"recommendations": ["建议1"]},
                },
                "changelog": [],
            }
        }
        context = json.loads(get_blackboard_for_context(session_state, "strategist"))
        assert "research" in context["data"]
        assert "analysis" in context["data"]
        assert "strategy" in context["data"]

    def test_team_lead_context_scope(self):
        """team_lead 的上下文包含全量数据"""
        session_state = {
            "blackboard": {
                "version": 3,
                "data": {
                    "research": {"key_laws": ["法条A"]},
                    "analysis": {"risk_clauses": ["风险1"]},
                    "strategy": {"recommendations": ["建议1"]},
                },
                "changelog": [],
            }
        }
        context = json.loads(get_blackboard_for_context(session_state, "team_lead"))
        assert context["data"] == session_state["blackboard"]["data"]

    def test_changelog_not_in_context(self):
        """上下文注入不包含 changelog"""
        session_state = {
            "blackboard": {
                "version": 1,
                "data": {"research": {}},
                "changelog": [{"version": 1, "key": "test"}],
            }
        }
        context_str = get_blackboard_for_context(session_state, "researcher")
        assert "changelog" not in context_str


# ============================================
# 辅助函数测试
# ============================================

class TestHelperFunctions:
    """辅助函数"""

    def test_resolve_path(self):
        """_resolve_path 正确解析点号路径"""
        data = {"a": {"b": {"c": "value"}}}
        assert _resolve_path(data, "a.b.c") == "value"
        assert _resolve_path(data, "a.b") == {"c": "value"}
        assert _resolve_path(data, "a.x") is _SENTINEL

    def test_set_path(self):
        """_set_path 正确设置嵌套路径"""
        data = {}
        _set_path(data, "a.b.c", "value")
        assert data == {"a": {"b": {"c": "value"}}}

    def test_list_keys(self):
        """_list_keys 列出所有点号路径"""
        data = {"a": {"b": 1, "c": 2}, "d": 3}
        keys = _list_keys(data)
        assert "a.b" in keys
        assert "a.c" in keys
        assert "d" in keys

    def test_check_write_permission(self):
        """_check_write_permission 权限校验"""
        assert _check_write_permission("researcher", "research.data") is None
        assert _check_write_permission("researcher", "analysis.data") is not None
        assert _check_write_permission("team_lead", "any.data") is None


# ============================================
# 工具工厂测试
# ============================================

class TestToolFactory:
    """工具工厂函数"""

    def test_create_blackboard_tools_returns_4_tools(self):
        """create_blackboard_tools 返回 4 个 Function 对象"""
        tools = create_blackboard_tools(author="researcher")
        assert len(tools) == 4
        assert tools[0].name == "read_blackboard"
        assert tools[1].name == "write_blackboard"
        assert tools[2].name == "list_blackboard_keys"
        assert tools[3].name == "get_blackboard_changelog"

    def test_tools_have_instructions(self):
        """主要工具包含指令说明"""
        tools = create_blackboard_tools(author="analyst")
        tool_dict = {t.name: t for t in tools}
        # read 和 write 工具必须有指令
        assert tool_dict["read_blackboard"].instructions is not None
        assert tool_dict["write_blackboard"].instructions is not None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
