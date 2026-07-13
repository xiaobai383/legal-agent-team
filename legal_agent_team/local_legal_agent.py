"""
⚖️ AI Legal Agent Team - 本地版（全离线，无需API Key）
====================================================
使用 Ollama 本地模型 + 本地 Qdrant，完全离线运行。
"""

import os
import tempfile
import streamlit as st

from agno.agent import Agent
from agno.team import Team
from agno.knowledge.knowledge import Knowledge
from agno.vectordb.qdrant import Qdrant
from agno.models.ollama import Ollama as OllamaModel
from agno.knowledge.embedder.ollama import OllamaEmbedder
from agno.vectordb.search import SearchType
from qdrant_client import models as qdrant_models
from agno.knowledge.reranker.sentence_transformer import SentenceTransformerReranker

# 共享黑板模块
from blackboard import create_blackboard_tools, get_blackboard_for_context

COLLECTION_NAME = "legal_knowledge"
OLLAMA_BASE_URL = "http://localhost:11434"
LLM_MODEL = "llama3.1:8b"          # LLM 模型
EMBEDDING_MODEL = "nomic-embed-text"  # Embedding 模型


def init_session_state():
    if "vector_db" not in st.session_state:
        st.session_state.vector_db = None
    if "legal_team" not in st.session_state:
        st.session_state.legal_team = None
    if "knowledge_base" not in st.session_state:
        st.session_state.knowledge_base = None
    if "processed_files" not in st.session_state:
        st.session_state.processed_files = set()


def init_qdrant():
    import requests
    try:
        requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=3)
    except Exception:
        st.error("🔴 Ollama 未运行！请先启动 Ollama")
        return None

    # 重排序器: 使用本地已缓存的 bge-reranker-large 模型
    reranker = SentenceTransformerReranker(
        model="BAAI/bge-reranker-large",
        top_n=5,
    )

    # 本地模式: 数据存储在本地文件，无需 Qdrant 服务器
    local_path = os.path.join(os.path.dirname(__file__), "qdrant_data")
    os.makedirs(local_path, exist_ok=True)

    vector_db = Qdrant(
        collection=COLLECTION_NAME,
        path=local_path,
        embedder=OllamaEmbedder(model=EMBEDDING_MODEL, url=OLLAMA_BASE_URL),
        search_type=SearchType.hybrid,
        hybrid_fusion_strategy=qdrant_models.Fusion.RRF,
        reranker=reranker,
    )

    return vector_db


def process_document(uploaded_file, vector_db):
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = os.path.join(tmp_dir, uploaded_file.name)
        with open(tmp_path, "wb") as f:
            f.write(uploaded_file.getbuffer())
        try:
            knowledge_base = Knowledge(vector_db=vector_db)
            with st.spinner("📤 正在处理文档..."):
                knowledge_base.add_content(path=tmp_path)
            return knowledge_base
        except Exception as e:
            raise Exception(f"处理失败: {str(e)}")


def create_legal_team(knowledge_base):
    """创建 4 个法律 Agent 组成的协作团队（集成共享黑板）"""
    llm = OllamaModel(id=LLM_MODEL, url=OLLAMA_BASE_URL)

    # 黑板初始状态
    initial_bb = {"blackboard": {"version": 0, "data": {}, "changelog": []}}

    # ---- Agent 1: 法律研究员 ----
    legal_researcher = Agent(
        name="Legal Researcher",
        role="法律研究专家",
        model=llm,
        tools=[
            *create_blackboard_tools(author="researcher"),
        ],
        knowledge=knowledge_base,
        search_knowledge=True,
        instructions=[
            "【当前黑板状态】\n" + get_blackboard_for_context(initial_bb, "researcher"),
            "你是一位资深法律研究员。",
            "搜索知识库，查找相关的法律案例和法条。",
            "【协作指令】完成研究后，用 read_blackboard 获取 version，"
            "再用 write_blackboard(key='research.key_laws', value=[...], expected_version=N) 写入。",
            "【权限提示】你只能写入 research.* 和 shared_context.* 路径。",
            "提供详细的研究摘要，引用文档具体条款。",
            "请用中文回答。",
        ],
        markdown=True,
        add_session_state_to_context=False,
    )

    # ---- Agent 2: 合同分析师 ----
    contract_analyst = Agent(
        name="Contract Analyst",
        role="合同分析专家",
        model=llm,
        tools=[
            *create_blackboard_tools(author="analyst"),
        ],
        knowledge=knowledge_base,
        search_knowledge=True,
        instructions=[
            "【当前黑板状态】\n" + get_blackboard_for_context(initial_bb, "analyst"),
            "你是一位资深合同审查专家。",
            "【协作指令】先用 read_blackboard 查看 research.* 中研究员的发现，记录 version。",
            "【协作指令】完成后用 write_blackboard(key='analysis.risk_clauses', "
            "value=[...], expected_version=N) 写入。",
            "【权限提示】你只能写入 analysis.* 和 shared_context.* 路径。",
            "全面审查合同，识别关键条款、义务和潜在问题。",
            "引用文档中的具体条款进行分析。",
            "请用中文回答。",
        ],
        markdown=True,
        add_session_state_to_context=False,
    )

    # ---- Agent 3: 法律策略师 ----
    legal_strategist = Agent(
        name="Legal Strategist",
        role="法律策略专家",
        model=llm,
        tools=[
            *create_blackboard_tools(author="strategist"),
        ],
        knowledge=knowledge_base,
        search_knowledge=True,
        instructions=[
            "【当前黑板状态】\n" + get_blackboard_for_context(initial_bb, "strategist"),
            "你是一位资深法律策略顾问。",
            "【协作指令】必须先用 read_blackboard 读取 research.* 和 analysis.*，再制定策略。",
            "【协作指令】完成后用 write_blackboard(key='strategy.recommendations', "
            "value=[...], expected_version=N) 写入。",
            "【权限提示】你只能写入 strategy.* 和 shared_context.* 路径。",
            "基于分析结果，制定全面的法律策略。",
            "提供可操作的建议。",
            "请用中文回答。",
        ],
        markdown=True,
        add_session_state_to_context=False,
    )

    # ---- Team Lead: 团队协调者 ----
    legal_team = Team(
        name="Legal Team Lead",
        model=llm,
        members=[legal_researcher, contract_analyst, legal_strategist],
        knowledge=knowledge_base,
        search_knowledge=True,
        instructions=[
            "【当前黑板状态】\n" + get_blackboard_for_context(initial_bb, "team_lead"),
            "你是一位资深法律团队负责人。",
            "【黑板协调】关注黑板版本号变化，确保各专家按顺序完成工作。",
            "【黑板协调】最终输出时，用 read_blackboard 整合 research/analysis/strategy。",
            "【乐观锁】如果收到 version_conflict 错误，重新读取后再操作。",
            "协调各专家，整合全面法律意见。",
            "请用中文回答。",
        ],
        markdown=True,
        session_state=initial_bb,
        add_session_state_to_context=False,
        share_member_interactions=True,
    )

    return legal_team


ANALYSIS_CONFIGS = {
    "合同审查 Contract Review": {
        "query": "Review this contract and identify key terms, obligations, and potential issues.",
        "agents": ["合同分析师"],
        "description": "详细审查合同条款、义务和潜在风险",
    },
    "法律研究 Legal Research": {
        "query": "Research relevant cases and precedents related to this document.",
        "agents": ["法律研究员"],
        "description": "检索和分析相关法律案例与判例",
    },
    "风险评估 Risk Assessment": {
        "query": "Analyze potential legal risks and liabilities in this document.",
        "agents": ["合同分析师", "法律策略师"],
        "description": "综合风险评估与策略建议",
    },
    "合规检查 Compliance Check": {
        "query": "Check this document for regulatory compliance issues.",
        "agents": ["法律研究员", "合同分析师", "法律策略师"],
        "description": "全面的法律合规性分析",
    },
    "自定义查询 Custom Query": {
        "query": None,
        "agents": ["法律研究员", "合同分析师", "法律策略师"],
        "description": "使用所有 Agent 进行自定义分析",
    },
}


def main():
    st.set_page_config(
        page_title="本地法律智能体团队 - Local Legal Agent",
        page_icon="⚖️",
        layout="wide",
    )
    init_session_state()

    st.title("⚖️ 本地 AI Legal Agent Team")
    st.markdown("**全离线运行** — 无需任何 API Key，使用 Ollama 本地模型")
    st.divider()

    # 初始化 Qdrant
    if not st.session_state.vector_db:
        with st.spinner("正在连接本地 Qdrant..."):
            st.session_state.vector_db = init_qdrant()
        if st.session_state.vector_db:
            st.success("✅ Qdrant 已连接")
        else:
            st.error("❌ Qdrant 连接失败")
            st.info(
                "请确保：\n"
                "1. Ollama 已启动: ollama serve\n"
                "2. Qdrant 已启动: docker run -p 6333:6333 qdrant/qdrant\n"
                "3. 已拉取模型: ollama pull nomic-embed-text && ollama pull llama3.1:8b"
            )
            return

    # 文档上传
    st.header("📄 上传法律文档")
    uploaded_file = st.file_uploader("选择 PDF 文件", type=["pdf"])

    if uploaded_file and uploaded_file.name not in st.session_state.processed_files:
        with st.spinner("正在处理文档..."):
            try:
                kb = process_document(uploaded_file, st.session_state.vector_db)
                st.session_state.knowledge_base = kb
                st.session_state.legal_team = create_legal_team(kb)
                st.session_state.processed_files.add(uploaded_file.name)
                st.success("✅ 文档已处理，法律团队已就绪！")
            except Exception as e:
                st.error(f"处理失败: {str(e)}")

    if st.session_state.legal_team:
        st.divider()
        st.header("🔍 分析选项")

        analysis_type = st.selectbox(
            "选择分析类型",
            list(ANALYSIS_CONFIGS.keys()),
        )

        config = ANALYSIS_CONFIGS[analysis_type]
        st.info(f"📋 {config['description']}")
        st.write(f"🤖 参与 Agent: {', '.join(config['agents'])}")

        user_query = ""
        if analysis_type == "自定义查询 Custom Query":
            user_query = st.text_area(
                "请输入你的法律问题：",
                placeholder="例如：这份合同中的免责条款是否有效？",
                height=120,
            )

        if st.button("🚀 开始分析", use_container_width=True, type="primary"):
            if analysis_type == "自定义查询 Custom Query" and not user_query.strip():
                st.warning("请先输入问题")
                st.stop()

            with st.spinner("🤖 法律团队正在分析中（通过共享黑板协作，本地模型较慢）..."):
                try:
                    # 黑板协作协议
                    bb_protocol = (
                        "\n【黑板协作协议】\n"
                        "1. 每个专家先用 read_blackboard 获取当前黑板状态和 version\n"
                        "2. 完成分析后用 write_blackboard 写入发现，必须传入 expected_version\n"
                        "3. 如果收到 version_conflict，用返回的 latest_data 重新决策后重试\n"
                        "4. Team Lead 最终用 read_blackboard 整合所有发现\n"
                    )

                    if analysis_type != "自定义查询 Custom Query":
                        query = f"""
                        Using the uploaded document as reference:
                        Primary Analysis Task: {config['query']}
                        Focus Areas: {', '.join(config['agents'])}
                        Please search the knowledge base. 请用中文回答。
                        {bb_protocol}
                        """
                    else:
                        query = f"""
                        Using the uploaded document as reference:
                        {user_query}
                        Please search the knowledge base. 请用中文回答。
                        {bb_protocol}
                        """

                    response = st.session_state.legal_team.run(query)

                    tabs = st.tabs(["📊 详细分析", "📌 关键点", "💡 建议", "📋 黑板状态"])

                    with tabs[0]:
                        st.markdown("### 详细分析")
                        content = response.content or ""
                        st.markdown(content)

                    with tabs[1]:
                        st.markdown("### 关键点")
                        kp = st.session_state.legal_team.run(
                            f"Summarize key points from: {response.content}. 请用中文。"
                        )
                        st.markdown(kp.content or "")

                    with tabs[2]:
                        st.markdown("### 建议")
                        rec = st.session_state.legal_team.run(
                            f"Give recommendations based on: {response.content}. 请用中文。"
                        )
                        st.markdown(rec.content or "")

                    # 黑板状态展示
                    with tabs[3]:
                        st.markdown("### 共享黑板状态")
                        bb_state = st.session_state.legal_team.session_state.get("blackboard", {})
                        st.json(bb_state)

                        if bb_state.get("changelog"):
                            st.markdown("#### 变更历史")
                            for entry in bb_state["changelog"]:
                                st.markdown(
                                    f"- **v{entry['version']}** | "
                                    f"`{entry['key']}` | "
                                    f"by **{entry['author']}** | "
                                    f"{entry.get('timestamp', '')}"
                                )

                except Exception as e:
                    st.error(f"分析出错: {str(e)}")

    st.divider()
    st.caption("⚠️ 本工具仅供学习和参考，不构成正式法律意见。")


if __name__ == "__main__":
    main()
