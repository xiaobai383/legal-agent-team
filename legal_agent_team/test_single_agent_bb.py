"""单 Agent 黑板工具调用测试"""
import json
import os
import sys
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(__file__))
load_dotenv()

from agno.agent import Agent
from agno.models.openai import OpenAIChat
from blackboard import create_blackboard_tools, get_blackboard_for_context, _global_blackboard, reset_blackboard

# 重置黑板
reset_blackboard()

# 初始化 LLM
llm = OpenAIChat(
    id=os.getenv("LLM_MODEL", "deepseek-chat"),
    api_key=os.getenv("DEEPSEEK_API_KEY"),
    base_url=os.getenv("DEEPSEEK_API_BASE", "https://api.deepseek.com/v1"),
    role_map={"system": "system", "user": "user", "assistant": "assistant", "tool": "tool"},
)

initial_bb = {"blackboard": {"version": 0, "data": {}, "changelog": []}}

agent = Agent(
    name="Test Agent",
    role="测试 Agent",
    model=llm,
    tools=create_blackboard_tools(author="researcher"),
    instructions=[
        "【当前黑板状态】\n" + get_blackboard_for_context(initial_bb, "researcher"),
        "你是一个测试 Agent。",
        "请执行以下操作:",
        "1. 用 read_blackboard 读取黑板当前状态",
        "2. 用 write_blackboard 写入: key='research.test', value='hello world'",
        "3. 再次用 read_blackboard 确认写入成功",
        "用中文回答。",
    ],
    markdown=True,
    add_session_state_to_context=False,
    session_state=initial_bb,
)

print("开始测试单 Agent 黑板调用...")
response = agent.run("请执行黑板读写测试")

print(f"\n回复: {response.content[:500] if response.content else '(无回复)'}")

# 检查全局黑板状态
from blackboard import _global_blackboard
bb = _global_blackboard or {}
print(f"\n黑板版本: {bb.get('version', 0)}")
print(f"黑板数据: {json.dumps(bb.get('data', {}), ensure_ascii=False, indent=2)}")
print(f"Changelog: {len(bb.get('changelog', []))} 条")
