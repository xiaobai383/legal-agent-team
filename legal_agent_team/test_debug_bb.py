"""调试: 验证黑板工具是否被调用"""
import json
import os
import sys
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(__file__))
load_dotenv()

from agno.agent import Agent
from agno.team import Team
from agno.models.openai import OpenAIChat
from blackboard import (
    create_blackboard_tools,
    get_blackboard_for_context,
    _global_blackboard,
    reset_blackboard,
)

reset_blackboard()

llm = OpenAIChat(
    id=os.getenv("LLM_MODEL", "deepseek-chat"),
    api_key=os.getenv("DEEPSEEK_API_KEY"),
    base_url=os.getenv("DEEPSEEK_API_BASE", "https://api.deepseek.com/v1"),
    role_map={"system": "system", "user": "user", "assistant": "assistant", "tool": "tool"},
)

initial_bb = {"blackboard": {"version": 0, "data": {}, "changelog": []}}

# 简单 Agent - 只做黑板写入
simple_agent = Agent(
    name="Writer",
    role="写入测试",
    model=llm,
    tools=create_blackboard_tools(author="researcher"),
    instructions=[
        "你是一个测试 Agent。",
        "请用 write_blackboard 写入: key='research.test', value='hello'",
        "写完后用 read_blackboard 确认。",
    ],
    markdown=True,
    add_session_state_to_context=False,
    session_state=initial_bb,
)

# 简单 Team
team = Team(
    name="Test Team",
    model=llm,
    members=[simple_agent],
    instructions=["委派任务给 Writer，让它写入黑板。"],
    session_state=initial_bb,
    add_session_state_to_context=False,
)

print("执行 Team.run()...")
response = team.run("请 Writer 写入黑板")

print(f"\n回复: {response.content[:300] if response.content else '(无回复)'}")

# 检查全局黑板
from blackboard import _global_blackboard
bb = _global_blackboard or {}
print(f"\n全局黑板版本: {bb.get('version', 0)}")
print(f"全局黑板数据: {json.dumps(bb.get('data', {}), ensure_ascii=False)}")

# 检查 team session_state
team_bb = team.session_state.get("blackboard", {}) if team.session_state else {}
print(f"Team session_state 版本: {team_bb.get('version', 0)}")
