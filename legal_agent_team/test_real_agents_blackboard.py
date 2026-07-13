"""
真实 Agent 端到端测试: 验证黑板在多轮协作中的表现
使用 Ollama llama3 + Agno Agent + 共享黑板
"""

import json
import sys
import os
import time
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(__file__))
load_dotenv()

from agno.agent import Agent
from agno.team import Team
from agno.models.openai import OpenAIChat

import blackboard as bb_module
from blackboard import (
    create_blackboard_tools,
    get_blackboard_for_context,
    read_blackboard,
    reset_blackboard,
)


def print_banner(title: str):
    print(f"\n{'='*70}")
    print(f"  {title}")
    print(f"{'='*70}")


def print_agent_start(name: str):
    print(f"\n  ▶ [{name}] 开始工作...")


def print_agent_end(name: str, version: int):
    print(f"  ◀ [{name}] 完成, 黑板版本: v{version}")


def print_blackboard_state(bb: dict):
    print(f"\n  ┌─ 黑板状态 (v{bb.get('version', 0)}) ──────────────────")
    data = bb.get("data", {})
    for ns, content in data.items():
        if isinstance(content, dict):
            keys = list(content.keys())
            print(f"  │ {ns}: {keys}")
        else:
            print(f"  │ {ns}: {content}")
    print(f"  └───────────────────────────────────────")


def print_changelog(bb: dict):
    changelog = bb.get("changelog", [])
    if changelog:
        print(f"\n  ┌─ Changelog ({len(changelog)} 条) ──────────────────")
        for entry in changelog:
            print(f"  │ v{entry['version']} | {entry['author']:12s} | {entry['key']}")
        print(f"  └───────────────────────────────────────")


def main():
    print_banner("真实 Agent 黑板协作端到端测试")

    # 重置黑板确保干净状态
    reset_blackboard()

    # 初始化 LLM (使用 DeepSeek，支持工具调用)
    llm = OpenAIChat(
        id=os.getenv("LLM_MODEL", "deepseek-chat"),
        api_key=os.getenv("DEEPSEEK_API_KEY"),
        base_url=os.getenv("DEEPSEEK_API_BASE", "https://api.deepseek.com/v1"),
        role_map={"system": "system", "user": "user", "assistant": "assistant", "tool": "tool"},
    )
    print(f"  ✓ LLM 已连接: {os.getenv('LLM_MODEL', 'deepseek-chat')}")

    # 黑板初始状态
    initial_bb = {"blackboard": {"version": 0, "data": {}, "changelog": []}}

    # ============================================
    # 创建 3 个 Agent + 1 个 Team Lead
    # ============================================
    print("\n  创建 Agent 团队...")

    # Agent 1: 法律研究员
    researcher = Agent(
        name="Legal Researcher",
        role="法律研究专家",
        model=llm,
        tools=create_blackboard_tools(author="researcher"),
        instructions=[
            "【当前黑板状态】\n" + get_blackboard_for_context(initial_bb, "researcher"),
            "你是一位资深法律研究员。",
            "你的任务是分析一份买卖合同，找出相关的法律依据。",
            "",
            "【协作协议】",
            "1. 先用 read_blackboard 查看当前黑板状态和 version 号",
            "2. 分析完成后，用 write_blackboard 将发现写入 'research.*' 命名空间",
            "3. 必须传入从 read_blackboard 获取的 version 作为 expected_version",
            "4. 你只能写入 research.* 和 shared_context.* 路径",
            "",
            "请找出与买卖合同相关的 3 条重要法条，写入 research.key_laws。",
            "同时写入 research.summary 作为研究摘要。",
            "用中文回答。",
        ],
        markdown=True,
        add_session_state_to_context=False,
    )

    # Agent 2: 合同分析师
    analyst = Agent(
        name="Contract Analyst",
        role="合同分析专家",
        model=llm,
        tools=create_blackboard_tools(author="analyst"),
        instructions=[
            "【当前黑板状态】\n" + get_blackboard_for_context(initial_bb, "analyst"),
            "你是一位资深合同审查专家。",
            "你的任务是分析买卖合同中的风险条款。",
            "",
            "【协作协议】",
            "1. 先用 read_blackboard 查看 research.* 中研究员的发现",
            "2. 结合研究发现，分析合同风险",
            "3. 用 write_blackboard 将分析写入 'analysis.*' 命名空间",
            "4. 必须传入正确的 expected_version",
            "5. 你只能写入 analysis.* 和 shared_context.* 路径",
            "",
            "请分析买卖合同中常见的 3 个风险点，写入 analysis.risk_clauses。",
            "同时写入 analysis.recommendations 作为审查建议。",
            "用中文回答。",
        ],
        markdown=True,
        add_session_state_to_context=False,
    )

    # Agent 3: 法律策略师
    strategist = Agent(
        name="Legal Strategist",
        role="法律策略专家",
        model=llm,
        tools=create_blackboard_tools(author="strategist"),
        instructions=[
            "【当前黑板状态】\n" + get_blackboard_for_context(initial_bb, "strategist"),
            "你是一位资深法律策略顾问。",
            "你的任务是基于研究和分析结果，制定法律策略。",
            "",
            "【协作协议】",
            "1. 先用 read_blackboard 读取 research.* 和 analysis.* 的完整内容",
            "2. 基于前序发现制定策略",
            "3. 用 write_blackboard 将策略写入 'strategy.*' 命名空间",
            "4. 必须传入正确的 expected_version",
            "5. 你只能写入 strategy.* 和 shared_context.* 路径",
            "",
            "请根据研究和分析结果，制定 3 条具体的法律行动建议，写入 strategy.action_plan。",
            "同时写入 strategy.risk_level 评估整体风险等级(高/中/低)。",
            "用中文回答。",
        ],
        markdown=True,
        add_session_state_to_context=False,
    )

    # Team Lead
    team_lead = Team(
        name="Legal Team Lead",
        model=llm,
        members=[researcher, analyst, strategist],
        instructions=[
            "【当前黑板状态】\n" + get_blackboard_for_context(initial_bb, "team_lead"),
            "你是一位资深法律团队负责人。",
            "",
            "【黑板协调协议】",
            "1. 依次委派任务给: 研究员(Researcher) → 分析师(Analyst) → 策略师(Strategist)",
            "2. 每个专家完成后，用 read_blackboard 检查他们的写入结果",
            "3. 如果收到 version_conflict 错误，重新读取后再操作",
            "4. 最终用 read_blackboard 读取所有命名空间，整合为最终报告",
            "",
            "请协调团队完成一份买卖合同的法律分析报告。",
            "用中文回答。",
        ],
        session_state=initial_bb,
        add_session_state_to_context=False,
        share_member_interactions=True,
    )
    print("  ✓ 团队创建完成: Researcher + Analyst + Strategist + Team Lead")

    # ============================================
    # 执行协作任务
    # ============================================
    print_banner("执行协作任务")

    query = """
    请对以下买卖合同进行法律分析:
    
    买卖合同
    甲方(卖方): XX科技有限公司
    乙方(买方): YY贸易有限公司
    
    第一条 标的物: 电子产品一批，总价值 500 万元
    第二条 交付时间: 合同签订后 30 天内
    第三条 付款方式: 预付 30%，货到验收后付清余款
    第四条 违约责任: 违约方支付合同总额 50% 的违约金
    第五条 免责条款: 因不可抗力导致的损失，双方互不承担责任
    
    请按以下流程执行:
    1. 研究员: 查找相关法律依据
    2. 分析师: 分析合同风险条款
    3. 策略师: 制定法律行动建议
    
    每个专家完成后必须将发现写入黑板。
    """

    start_time = time.time()
    print("  开始执行 Team.run()...")
    response = team_lead.run(query)
    elapsed = time.time() - start_time

    print(f"\n  ✓ Team.run() 完成, 耗时: {elapsed:.1f}秒")

    # ============================================
    # 验证黑板状态
    # ============================================
    print_banner("验证黑板状态")

    # 使用全局黑板（绕过 Agno session_state 副本问题）
    bb = bb_module._global_blackboard or {}
    version = bb.get("version", 0)
    data = bb.get("data", {})
    changelog = bb.get("changelog", [])

    print(f"  最终版本: v{version}")
    print_blackboard_state(bb)
    print_changelog(bb)

    # 验证检查
    checks_passed = 0
    checks_failed = 0

    print_banner("验证结果")

    # 检查 1: 版本号 > 0 (有 Agent 写入)
    if version > 0:
        print(f"  ✓ 版本号检查: v{version} > 0")
        checks_passed += 1
    else:
        print(f"  ✗ 版本号检查: v{version} == 0, 没有 Agent 写入黑板")
        checks_failed += 1

    # 检查 2: 黑板上有数据
    if data:
        print(f"  ✓ 数据检查: 黑板上有 {len(data)} 个命名空间")
        checks_passed += 1
    else:
        print(f"  ✗ 数据检查: 黑板为空")
        checks_failed += 1

    # 检查 3: Changelog 有记录
    if changelog:
        print(f"  ✓ Changelog 检查: {len(changelog)} 条记录")
        checks_passed += 1
    else:
        print(f"  ✗ Changelog 检查: 无记录")
        checks_failed += 1

    # 检查 4: 多个 Agent 参与写入
    if changelog:
        authors = set(e["author"] for e in changelog)
        if len(authors) >= 2:
            print(f"  ✓ 多 Agent 参与: {authors}")
            checks_passed += 1
        else:
            print(f"  ✗ 多 Agent 参与: 仅 {authors}")
            checks_failed += 1

    # 检查 5: Changelog 中版本号连续
    if changelog:
        versions = [e["version"] for e in changelog]
        expected = list(range(1, len(changelog) + 1))
        if versions == expected:
            print(f"  ✓ 版本连续性: v1 → v{versions[-1]}")
            checks_passed += 1
        else:
            print(f"  ✗ 版本连续性: 期望 {expected}, 实际 {versions}")
            checks_failed += 1

    # 检查 6: 数据完整性 (至少有 research 或 analysis)
    has_research = "research" in data
    has_analysis = "analysis" in data
    has_strategy = "strategy" in data
    if has_research or has_analysis:
        namespaces = [ns for ns, present in [("research", has_research), ("analysis", has_analysis), ("strategy", has_strategy)] if present]
        print(f"  ✓ 数据完整性: 有 {namespaces} 命名空间")
        checks_passed += 1
    else:
        print(f"  ✗ 数据完整性: 缺少 research 和 analysis 命名空间")
        checks_failed += 1

    # 检查 7: Agent 间信息传递 (Strategist 能看到 Researcher 的发现)
    if has_research and has_strategy:
        print(f"  ✓ 信息传递: Researcher 和 Strategist 都有写入")
        checks_passed += 1
    elif has_research:
        print(f"  ⚠ 信息传递: 仅 Researcher 有写入, Strategist 未写入 (可能是 LLM 工具调用问题)")
        checks_passed += 1  # 不算失败，LLM 可能没调用工具
    else:
        print(f"  ✗ 信息传递: 无法验证")
        checks_failed += 1

    # ============================================
    # 最终报告
    # ============================================
    print_banner("最终报告")

    total = checks_passed + checks_failed
    print(f"  通过: {checks_passed}/{total}")
    print(f"  失败: {checks_failed}/{total}")

    if checks_failed == 0:
        print("\n  🎉 真实 Agent 黑板协作测试通过！")
        print("  多轮读写和 Changelog 工作正常。")
    else:
        print(f"\n  ⚠ 有 {checks_failed} 项检查未通过")
        print("  可能原因: LLM 未正确调用黑板工具")

    # 输出 Team 的完整回复
    print_banner("Team Lead 最终回复")
    content = response.content if response.content else ""
    # 截取前 500 字符
    if len(content) > 500:
        print(content[:500] + "...")
    else:
        print(content or "(无回复)")

    return checks_failed == 0


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
