"""
端到端测试: 验证共享黑板的乐观锁和权限校验
模拟 Researcher → Analyst → Strategist → Team Lead 的完整协作流程
"""

import json
import sys
import os

# 添加当前目录到 path
sys.path.insert(0, os.path.dirname(__file__))

from blackboard import (
    read_blackboard,
    write_blackboard,
    list_blackboard_keys,
    get_blackboard_changelog,
    get_blackboard_for_context,
    _init_blackboard,
    reset_blackboard,
    _global_blackboard,
)
from dataclasses import dataclass
from typing import Any, Dict, Optional


@dataclass
class MockRunContext:
    run_id: str = "e2e-test-001"
    session_id: str = "e2e-session-001"
    user_id: Optional[str] = None
    session_state: Optional[Dict[str, Any]] = None


def print_section(title: str):
    print(f"\n{'='*60}")
    print(f"  {title}")
    print(f"{'='*60}")


def print_result(label: str, result: dict):
    status = result.get("status", result.get("error", "unknown"))
    print(f"  [{status.upper()}] {label}")
    if "version" in result:
        print(f"         version: {result['version']}")
    if "message" in result:
        print(f"         message: {result['message']}")


def test_e2e_workflow():
    """端到端协作流程测试"""
    reset_blackboard()  # 确保干净状态
    ctx = MockRunContext()
    passed = 0
    failed = 0

    # ============================================
    # 阶段 1: Researcher 工作
    # ============================================
    print_section("阶段 1: Researcher 工作")

    # 1.1 Researcher 读取黑板
    read_result = json.loads(read_blackboard(ctx))
    version = read_result["version"]
    print(f"  Researcher 读取黑板: version={version}")
    assert version == 0, f"初始版本应为 0, 实际为 {version}"
    passed += 1

    # 1.2 Researcher 写入研究发现
    write_result = json.loads(write_blackboard(
        ctx,
        key="research.key_laws",
        value=["《民法典》第502条 - 合同成立", "《民法典》第577条 - 违约责任"],
        expected_version=version,
        author="researcher"
    ))
    print_result("Researcher 写入 research.key_laws", write_result)
    assert write_result["status"] == "success", "Researcher 写入应成功"
    assert write_result["version"] == 1, "版本应为 1"
    passed += 1

    # 1.3 Researcher 写入案例
    write_result = json.loads(write_blackboard(
        ctx,
        key="research.relevant_cases",
        value=[{"title": "经典案例A", "year": 2023, "court": "最高法"}],
        expected_version=1,
        author="researcher"
    ))
    print_result("Researcher 写入 research.relevant_cases", write_result)
    assert write_result["status"] == "success"
    assert write_result["version"] == 2
    passed += 1

    # ============================================
    # 阶段 2: 权限校验测试
    # ============================================
    print_section("阶段 2: 权限校验测试")

    # 2.1 Researcher 尝试写入 analysis 路径 → 应被拒绝
    perm_result = json.loads(write_blackboard(
        ctx,
        key="analysis.risk_clauses",
        value=["不应写入这里"],
        expected_version=2,
        author="researcher"
    ))
    print_result("Researcher 尝试写入 analysis.risk_clauses", perm_result)
    assert perm_result["error"] == "permission_denied", "应被权限拒绝"
    assert "researcher" in perm_result["message"]
    print("  ✓ 权限校验生效: researcher 无权写入 analysis.*")
    passed += 1

    # 2.2 Researcher 尝试写入 strategy 路径 → 应被拒绝
    perm_result = json.loads(write_blackboard(
        ctx,
        key="strategy.recommendations",
        value=["不应写入这里"],
        expected_version=2,
        author="researcher"
    ))
    print_result("Researcher 尝试写入 strategy.recommendations", perm_result)
    assert perm_result["error"] == "permission_denied"
    print("  ✓ 权限校验生效: researcher 无权写入 strategy.*")
    passed += 1

    # 2.3 Researcher 可以写入 shared_context
    write_result = json.loads(write_blackboard(
        ctx,
        key="shared_context.document_type",
        value="买卖合同",
        expected_version=2,
        author="researcher"
    ))
    print_result("Researcher 写入 shared_context.document_type", write_result)
    assert write_result["status"] == "success", "shared_context 应对所有人可写"
    passed += 1

    # ============================================
    # 阶段 3: 乐观锁测试
    # ============================================
    print_section("阶段 3: 乐观锁测试")

    # 3.1 Analyst 用旧版本号写入 → 应触发版本冲突
    conflict_result = json.loads(write_blackboard(
        ctx,
        key="analysis.risk_clauses",
        value=["免责条款效力存疑"],
        expected_version=0,  # 故意用旧版本
        author="analyst"
    ))
    print_result("Analyst 用旧版本 v0 写入", conflict_result)
    assert conflict_result["error"] == "version_conflict", "应触发版本冲突"
    assert conflict_result["expected"] == 0
    assert conflict_result["actual"] == 3  # 当前已是 v3
    assert "latest_data" in conflict_result, "应返回最新数据"
    print(f"  ✓ 乐观锁生效: expected=v0, actual=v3, 返回 latest_data")
    passed += 1

    # 3.2 Analyst 用返回的 actual 版本重试 → 应成功
    actual_version = conflict_result["actual"]
    retry_result = json.loads(write_blackboard(
        ctx,
        key="analysis.risk_clauses",
        value=["免责条款效力存疑", "违约金比例过高"],
        expected_version=actual_version,
        author="analyst"
    ))
    print_result(f"Analyst 用正确版本 v{actual_version} 重试", retry_result)
    assert retry_result["status"] == "success"
    assert retry_result["version"] == 4
    passed += 1

    # 3.3 Analyst 继续写入
    write_result = json.loads(write_blackboard(
        ctx,
        key="analysis.obligations",
        value=["甲方: 交付货物", "乙方: 支付货款"],
        expected_version=4,
        author="analyst"
    ))
    print_result("Analyst 写入 analysis.obligations", write_result)
    assert write_result["status"] == "success"
    assert write_result["version"] == 5
    passed += 1

    # ============================================
    # 阶段 4: Strategist 工作 (读取前序结果)
    # ============================================
    print_section("阶段 4: Strategist 工作")

    # 4.1 Strategist 读取黑板 (应看到 research 和 analysis)
    read_result = json.loads(read_blackboard(ctx, key="research.key_laws"))
    print(f"  Strategist 读取 research.key_laws: {read_result['value']}")
    assert "《民法典》第502条" in str(read_result["value"]), "应看到 Researcher 的发现"
    passed += 1

    read_result = json.loads(read_blackboard(ctx, key="analysis.risk_clauses"))
    print(f"  Strategist 读取 analysis.risk_clauses: {read_result['value']}")
    assert "免责条款效力存疑" in str(read_result["value"]), "应看到 Analyst 的发现"
    passed += 1

    # 4.2 Strategist 写入策略
    write_result = json.loads(write_blackboard(
        ctx,
        key="strategy.recommendations",
        value=[
            "建议1: 重新协商免责条款，确保符合《民法典》第506条",
            "建议2: 违约金比例建议调整为合同标的的 15%-20%",
            "建议3: 明确交付时间和验收标准",
        ],
        expected_version=5,
        author="strategist"
    ))
    print_result("Strategist 写入 strategy.recommendations", write_result)
    assert write_result["status"] == "success"
    assert write_result["version"] == 6
    passed += 1

    # 4.3 Strategist 尝试写入 research → 应被拒绝
    perm_result = json.loads(write_blackboard(
        ctx,
        key="research.new_findings",
        value=["不应写入"],
        expected_version=6,
        author="strategist"
    ))
    print_result("Strategist 尝试写入 research.*", perm_result)
    assert perm_result["error"] == "permission_denied"
    print("  ✓ 权限校验生效: strategist 无权写入 research.*")
    passed += 1

    # ============================================
    # 阶段 5: Team Lead 整合
    # ============================================
    print_section("阶段 5: Team Lead 整合")

    # 5.1 Team Lead 读取全部数据
    full_bb = json.loads(read_blackboard(ctx))
    print(f"  Team Lead 读取黑板: version={full_bb['version']}")
    assert full_bb["version"] == 6
    assert "research" in full_bb["data"]
    assert "analysis" in full_bb["data"]
    assert "strategy" in full_bb["data"]
    print("  ✓ Team Lead 看到所有命名空间: research, analysis, strategy")
    passed += 1

    # 5.2 Team Lead 可以写入任意路径
    write_result = json.loads(write_blackboard(
        ctx,
        key="shared_context.final_summary",
        value="综合法律意见: 合同存在3项风险，建议采取4项措施",
        expected_version=6,
        author="team_lead"
    ))
    print_result("Team Lead 写入 shared_context.final_summary", write_result)
    assert write_result["status"] == "success"
    passed += 1

    # ============================================
    # 阶段 6: 验证最终状态
    # ============================================
    print_section("阶段 6: 验证最终状态")

    # 6.1 检查最终版本号
    final_bb = json.loads(read_blackboard(ctx))
    print(f"  最终版本: v{final_bb['version']}")
    assert final_bb["version"] == 7, f"最终版本应为 7, 实际为 {final_bb['version']}"
    passed += 1

    # 6.2 检查数据完整性
    assert final_bb["data"]["research"]["key_laws"] is not None
    assert final_bb["data"]["research"]["relevant_cases"] is not None
    assert final_bb["data"]["analysis"]["risk_clauses"] is not None
    assert final_bb["data"]["analysis"]["obligations"] is not None
    assert final_bb["data"]["strategy"]["recommendations"] is not None
    assert final_bb["data"]["shared_context"]["document_type"] == "买卖合同"
    assert final_bb["data"]["shared_context"]["final_summary"] is not None
    print("  ✓ 数据完整性验证通过")
    passed += 1

    # 6.3 检查 changelog
    changelog = json.loads(get_blackboard_changelog(ctx, last_n=20))
    print(f"  Changelog 条目数: {len(changelog['recent_changes'])}")
    assert len(changelog["recent_changes"]) == 7

    authors = set(e["author"] for e in changelog["recent_changes"])
    print(f"  参与 Agent: {authors}")
    assert "researcher" in authors
    assert "analyst" in authors
    assert "strategist" in authors
    assert "team_lead" in authors
    print("  ✓ Changelog 记录了所有 Agent 的操作")
    passed += 1

    # 6.4 验证按角色上下文注入
    import blackboard as bb_module
    bb_data = bb_module._global_blackboard or {}
    # 包装成 session_state 格式
    bb_state = {"blackboard": bb_data}
    print(f"  Debug: 黑板版本 = {bb_data.get('version', 0)}")
    researcher_ctx = json.loads(get_blackboard_for_context(bb_state, "researcher"))
    analyst_ctx = json.loads(get_blackboard_for_context(bb_state, "analyst"))
    strategist_ctx = json.loads(get_blackboard_for_context(bb_state, "strategist"))

    assert "research" in researcher_ctx["data"], f"researcher_ctx data: {researcher_ctx['data']}"
    assert "analysis" not in researcher_ctx["data"]
    assert "strategy" not in researcher_ctx["data"]

    assert "research" in analyst_ctx["data"]
    assert "analysis" in analyst_ctx["data"]
    assert "strategy" not in analyst_ctx["data"]

    assert "research" in strategist_ctx["data"]
    assert "analysis" in strategist_ctx["data"]
    assert "strategy" in strategist_ctx["data"]
    print("  ✓ 按角色上下文注入验证通过")
    passed += 1

    # 6.5 确认 changelog 不在上下文中
    assert "changelog" not in json.dumps(researcher_ctx)
    assert "changelog" not in json.dumps(analyst_ctx)
    print("  ✓ Changelog 未注入上下文")
    passed += 1

    # ============================================
    # 阶段 7: 边界情况测试
    # ============================================
    print_section("阶段 7: 边界情况测试")

    # 7.1 读取不存在的 key
    not_found = json.loads(read_blackboard(ctx, key="nonexistent.path"))
    assert "error" in not_found
    print("  ✓ 读取不存在的 key 返回友好错误")
    passed += 1

    # 7.2 列出所有 keys
    keys_result = json.loads(list_blackboard_keys(ctx))
    print(f"  黑板上共有 {len(keys_result['keys'])} 个键")
    assert "research.key_laws" in keys_result["keys"]
    assert "analysis.risk_clauses" in keys_result["keys"]
    assert "strategy.recommendations" in keys_result["keys"]
    print("  ✓ list_blackboard_keys 工作正常")
    passed += 1

    # 7.3 再次触发版本冲突并重试
    conflict = json.loads(write_blackboard(
        ctx, key="shared_context.note", value="test",
        expected_version=0, author="researcher"
    ))
    assert conflict["error"] == "version_conflict"
    retry = json.loads(write_blackboard(
        ctx, key="shared_context.note", value="test",
        expected_version=conflict["actual"], author="researcher"
    ))
    assert retry["status"] == "success"
    print("  ✓ 版本冲突后重试成功")
    passed += 1

    # ============================================
    # 测试结果汇总
    # ============================================
    print_section("测试结果汇总")
    total = passed + failed
    print(f"  通过: {passed}/{total}")
    print(f"  失败: {failed}/{total}")

    if failed == 0:
        print("\n  🎉 全部测试通过！黑板乐观锁和权限校验工作正常。")
    else:
        print(f"\n  ❌ 有 {failed} 个测试失败！")

    return failed == 0


if __name__ == "__main__":
    success = test_e2e_workflow()
    sys.exit(0 if success else 1)
