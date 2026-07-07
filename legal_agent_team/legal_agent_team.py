"""
⚖️ AI Legal Agent Team 法律智能体团队
=====================================
基于 Agno 框架的多智能体法律文档分析系统。
支持 DeepSeek / OpenAI / Groq 等多种 LLM，
支持本地 Ollama Embedding + Qdrant 向量数据库。

功能：
  - 上传法律文档（PDF）
  - 4个专业法律 Agent 协作分析
  - 合同审查 / 法律研究 / 风险评估 / 合规检查
"""

import os
import tempfile
import glob
import streamlit as st
from dotenv import load_dotenv

# ============================================
# 模型导入（兼容多种 LLM 后端）
# ============================================
from agno.agent import Agent
from agno.team import Team
from agno.knowledge.knowledge import Knowledge
from agno.vectordb.qdrant import Qdrant

# LLM 模型
from agno.models.openai import OpenAIChat

# Embedding 模型
from agno.knowledge.embedder.ollama import OllamaEmbedder

# 分块策略
from agno.knowledge.chunking.recursive import RecursiveChunking

# Qdrant 搜索类型
from agno.vectordb.search import SearchType

# 工具
from agno.tools.duckduckgo import DuckDuckGoTools

load_dotenv()

# 强制清空系统代理，避免 httpx/requests 通过无效代理连接（用户 Windows 注册表有代理但未运行）
os.environ["HTTP_PROXY"] = ""
os.environ["HTTPS_PROXY"] = ""
os.environ["http_proxy"] = ""
os.environ["https_proxy"] = ""
os.environ["NO_PROXY"] = "*"
os.environ["no_proxy"] = "*"

# ============================================
# 常量配置
# ============================================
COLLECTION_NAME = os.getenv("QDRANT_COLLECTION", "legal_documents")

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_API_BASE = os.getenv("DEEPSEEK_API_BASE", "https://api.deepseek.com/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "deepseek-chat")

OLLAMA_EMBEDDING_MODEL = os.getenv("OLLAMA_EMBEDDING_MODEL", "nomic-embed-text")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")

# ============================================
# 法律知识库预加载路径
# ============================================
# 将法律条文等基础文档放入 legal_knowledge/ 文件夹，
# 连接 Qdrant 后自动加载到向量数据库，持久保存无需重复上传
LEGAL_KNOWLEDGE_DIR = os.path.join(os.path.dirname(__file__), "legal_knowledge")

# ============================================
# 会话状态初始化
# ============================================
def init_session_state():
    if "llm_api_key" not in st.session_state:
        st.session_state.llm_api_key = DEEPSEEK_API_KEY
    if "llm_base_url" not in st.session_state:
        st.session_state.llm_base_url = DEEPSEEK_API_BASE
    if "llm_model" not in st.session_state:
        st.session_state.llm_model = LLM_MODEL
    if "qdrant_url" not in st.session_state:
        st.session_state.qdrant_url = os.getenv("QDRANT_URL", "http://localhost:6333")
    if "qdrant_api_key" not in st.session_state:
        st.session_state.qdrant_api_key = os.getenv("QDRANT_API_KEY", "")
    if "vector_db" not in st.session_state:
        st.session_state.vector_db = None
    if "legal_team" not in st.session_state:
        st.session_state.legal_team = None
    if "knowledge_base" not in st.session_state:
        st.session_state.knowledge_base = None
    if "processed_files" not in st.session_state:
        st.session_state.processed_files = set()
    if "ollama_available" not in st.session_state:
        st.session_state.ollama_available = None
    if "knowledge_seeded" not in st.session_state:
        st.session_state.knowledge_seeded = False


# ============================================
# Ollama 检查
# ============================================
def check_ollama():
    """检查本地 Ollama 服务是否可用（绕过系统代理）"""
    try:
        import requests
        resp = requests.get(
            f"{OLLAMA_BASE_URL}/api/tags",
            timeout=3,
            proxies={"http": None, "https": None},
        )
        if resp.status_code == 200:
            models = [m["name"] for m in resp.json().get("models", [])]
            st.session_state.ollama_available = True
            return True, models
        return False, []
    except Exception:
        st.session_state.ollama_available = False
        return False, []


# ============================================
# Qdrant 初始化
# ============================================
def init_qdrant():
    """初始化 Qdrant 向量数据库"""
    try:
        vector_db = Qdrant(
            collection=COLLECTION_NAME,
            url=st.session_state.qdrant_url,
            api_key=st.session_state.qdrant_api_key or None,
            embedder=OllamaEmbedder(
                id=OLLAMA_EMBEDDING_MODEL,
                host=OLLAMA_BASE_URL,
                dimensions=768,
            ),
        )
        return vector_db
    except Exception as e:
        st.error(f"🔴 Qdrant 连接失败: {str(e)}")
        return None


# ============================================
# 法律知识库预加载（持久化到 Qdrant）
# ============================================

def seed_legal_knowledge(vector_db):
    """将 legal_knowledge/ 中的基础法律文档加载到 Qdrant（仅首次，持久化不过期）"""
    # 检查 Qdrant 中是否已有数据（跨会话持久）
    try:
        collection_info = vector_db.client.get_collection(vector_db.collection)
        if collection_info.points_count > 0:
            st.session_state.knowledge_seeded = True
            return True
    except Exception:
        pass  # 查不到就继续尝试加载

    if st.session_state.knowledge_seeded:
        return True

    legal_dir = LEGAL_KNOWLEDGE_DIR
    if not os.path.isdir(legal_dir):
        os.makedirs(legal_dir, exist_ok=True)
        st.session_state.knowledge_seeded = True
        return True

    files = []
    for ext in ("*.pdf", "*.txt"):
        files.extend(glob.glob(os.path.join(legal_dir, ext)))

    if not files:
        st.session_state.knowledge_seeded = True
        return True

    with st.spinner(f"📚 正在加载 {len(files)} 份基础法律知识到向量库..."):
        try:
            knowledge_base = Knowledge(vector_db=vector_db)
            for f in files:
                knowledge_base.add_content(path=f)
            st.session_state.knowledge_base = knowledge_base
            st.session_state.knowledge_seeded = True
            return True
        except Exception as e:
            st.warning(f"基础法律知识加载失败（不影响使用）: {str(e)}")
            return False


# ============================================
# 文档处理（PDF / TXT → 向量数据库）
# ============================================
def process_document(uploaded_file, vector_db: Qdrant):
    """上传 PDF 文档 → 向量化存储到 Qdrant"""
    ext = os.path.splitext(uploaded_file.name)[1] or ".pdf"
    with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
        tmp.write(uploaded_file.getvalue())
        tmp_path = tmp.name

    try:
        knowledge_base = Knowledge(vector_db=vector_db)
        with st.spinner("📤 正在处理文档并存入知识库..."):
            knowledge_base.add_content(path=tmp_path)
        st.success("✅ 文档处理完成！")
        return knowledge_base
    except Exception as e:
        st.error(f"文档处理失败: {str(e)}")
        raise
    finally:
        try:
            os.unlink(tmp_path)
        except Exception:
            pass


# ============================================
# 创建 LLM 模型实例
# ============================================
def create_llm():
    """创建 LLM 实例（兼容 DeepSeek / OpenAI 等 OpenAI 兼容接口）"""
    api_key = st.session_state.llm_api_key
    base_url = st.session_state.llm_base_url
    model_name = st.session_state.llm_model

    return OpenAIChat(
        id=model_name,
        api_key=api_key,
        base_url=base_url,
        role_map={"system": "system", "user": "user", "assistant": "assistant", "tool": "tool"},
    )


# ============================================
# 创建法律智能体团队
# ============================================
def create_legal_team(knowledge_base):
    """创建 4 个法律 Agent 组成的协作团队"""
    llm = create_llm()

    # ---- Agent 1: 法律研究员 ----
    legal_researcher = Agent(
        name="Legal Researcher",
        role="法律研究专家 - 检索相关法律案例和判例",
        model=llm,
        tools=[DuckDuckGoTools()],
        knowledge=knowledge_base,
        search_knowledge=True,
        instructions=[
            "你是一位资深法律研究员。",
            "搜索知识库和网络，查找相关的法律案例、法条和判例。",
            "提供详细的研究摘要，并附上来源引用。",
            "引用上传文档中的具体条款作为依据。",
        ],
        markdown=True,
    )

    # ---- Agent 2: 合同分析师 ----
    contract_analyst = Agent(
        name="Contract Analyst",
        role="合同分析专家 - 审查合同条款和风险",
        model=llm,
        knowledge=knowledge_base,
        search_knowledge=True,
        instructions=[
            "你是一位资深合同审查专家。",
            "全面审查合同，识别关键条款、义务和潜在问题。",
            "引用文档中的具体条款进行分析。",
            "指出不明确或有风险的条款。",
        ],
        markdown=True,
    )

    # ---- Agent 3: 法律策略师 ----
    legal_strategist = Agent(
        name="Legal Strategist",
        role="法律策略专家 - 制定应对策略和风险评估",
        model=llm,
        knowledge=knowledge_base,
        search_knowledge=True,
        instructions=[
            "你是一位资深法律策略顾问。",
            "基于研究结果，制定全面的法律策略。",
            "提供可操作的建议，权衡风险与机遇。",
            "给出具体、实用的法律行动方案。",
        ],
        markdown=True,
    )

    # ---- Team Lead: 团队协调者 ----
    legal_team = Team(
        name="Legal Team Lead",
        model=llm,
        members=[legal_researcher, contract_analyst, legal_strategist],
        knowledge=knowledge_base,
        search_knowledge=True,
        instructions=[
            "你是一位资深法律团队负责人，协调多位法律专家。",
            "确保每个专家充分发挥其专长。",
            "整合各专家的分析，输出全面、有深度的法律意见。",
            "确保所有建议都有文档和法条依据。",
            "每次分析时，先搜索知识库获取相关信息。",
        ],
        markdown=True,
    )

    return legal_team


# ============================================
# 分析选项配置
# ============================================
ANALYSIS_CONFIGS = {
    "📑 合同审查": {
        "query": "Review this contract and identify key terms, obligations, and potential issues.",
        "agents": ["合同分析师"],
        "description": "详细审查合同条款、义务和潜在风险",
    },
    "🔍 法律研究": {
        "query": "Research relevant cases and precedents related to this document.",
        "agents": ["法律研究员"],
        "description": "检索和分析相关法律案例与判例",
    },
    "⚠️ 风险评估": {
        "query": "Analyze potential legal risks and liabilities in this document.",
        "agents": ["合同分析师", "法律策略师"],
        "description": "综合风险评估与策略建议",
    },
    "✅ 合规检查": {
        "query": "Check this document for regulatory compliance issues.",
        "agents": ["法律研究员", "合同分析师", "法律策略师"],
        "description": "全面的法律合规性分析",
    },
    "💭 自定义查询": {
        "query": None,
        "agents": ["法律研究员", "合同分析师", "法律策略师"],
        "description": "使用所有 Agent 进行自定义分析",
    },
}

ANALYSIS_ICONS = {}


# ============================================
# Streamlit 主界面
# ============================================
def main():
    st.set_page_config(
        page_title="AI Legal Agent Team - 法律智能体团队",
        page_icon="⚖️",
        layout="wide",
    )
    init_session_state()

    # ---- 顶部标题 ----
    st.title("⚖️ AI Legal Agent Team")
    st.markdown("**法律智能体团队** — 多智能体协作分析法律文档，提供专业法律意见")
    st.divider()

    # ========================
    # 侧边栏配置
    # ========================
    with st.sidebar:
        st.header("🔑 API 配置")

        # ---------- LLM 配置 ----------
        llm_provider = st.selectbox(
            "LLM 提供商",
            ["DeepSeek (推荐)", "OpenAI", "自定义 OpenAI 兼容"],
            index=0,
            help="选择 LLM 后端。DeepSeek 性价比高，国内访问快。",
        )

        if llm_provider == "DeepSeek (推荐)":
            default_key = DEEPSEEK_API_KEY or ""
            default_base = DEEPSEEK_API_BASE
            default_model = "deepseek-chat"
        elif llm_provider == "OpenAI":
            default_key = os.getenv("OPENAI_API_KEY", "")
            default_base = "https://api.openai.com/v1"
            default_model = "gpt-4o"
        else:
            default_key = ""
            default_base = "https://api.openai.com/v1"
            default_model = "deepseek-chat"

        api_key = st.text_input(
            "API Key",
            type="password",
            value=default_key,
            help="输入你的 API Key",
        )
        if api_key:
            st.session_state.llm_api_key = api_key

        base_url = st.text_input(
            "API Base URL",
            value=default_base,
            help="OpenAI 兼容接口的地址",
        )
        if base_url:
            st.session_state.llm_base_url = base_url

        model_name = st.text_input(
            "模型名称",
            value=default_model,
            help="如: deepseek-chat, gpt-4o, deepseek-reasoner",
        )
        if model_name:
            st.session_state.llm_model = model_name

        st.divider()

        # ---------- Ollama 检查 ----------
        st.header("🧠 Embedding 配置")
        st.info("自动使用本地 Ollama + nomic-embed-text 进行向量化")

        ollama_ok, ollama_models = check_ollama()

        if not ollama_ok:
            st.warning(
                "⚠️ Ollama 未运行！请先启动：\n\n"
                "1. 安装 Ollama: https://ollama.com/download\n"
                "2. 运行: ollama pull nomic-embed-text\n"
                "3. 启动: ollama serve\n\n"
                "或者在终端运行: ollama run nomic-embed-text"
            )
        else:
            emb_model_ready = any(OLLAMA_EMBEDDING_MODEL in m for m in ollama_models)
            if emb_model_ready:
                st.success(f"✅ Ollama 就绪 — {OLLAMA_EMBEDDING_MODEL}")
            else:
                st.warning(
                    f"⚠️ 未找到 {OLLAMA_EMBEDDING_MODEL} 模型\n"
                    f"请运行: ollama pull {OLLAMA_EMBEDDING_MODEL}"
                )

        st.divider()

        # ---------- Qdrant 配置 ----------
        st.header("🗄️ 向量数据库 (Qdrant)")

        qdrant_url = st.text_input(
            "Qdrant URL",
            value=st.session_state.qdrant_url,
            help="本地: http://localhost:6333  云端: 从 Qdrant Cloud 获取",
        )
        if qdrant_url:
            st.session_state.qdrant_url = qdrant_url

        qdrant_key = st.text_input(
            "Qdrant API Key（可选）",
            type="password",
            value=st.session_state.qdrant_api_key,
            help="本地 Qdrant 不需要；云端需要",
        )
        if qdrant_key:
            st.session_state.qdrant_api_key = qdrant_key

        if st.button("🔄 连接 Qdrant", use_container_width=True):
            st.session_state.vector_db = init_qdrant()
            if st.session_state.vector_db:
                seed_legal_knowledge(st.session_state.vector_db)

        if st.session_state.vector_db:
            st.success("✅ Qdrant 已连接")
        else:
            st.info("💡 点击上方按钮连接 Qdrant")

        st.divider()

        # ---------- Qdrant Docker 提示 ----------
        with st.expander("🐳 如何启动本地 Qdrant"):
            st.code(
                "docker run -p 6333:6333 qdrant/qdrant",
                language="bash",
            )
            st.markdown(
                "或在 [Qdrant Cloud](https://cloud.qdrant.io) 免费注册获取云端地址"
            )

        # ========================
        # 主界面：文档上传
        # ========================
    if not st.session_state.vector_db:
        st.info("👈 请先在侧边栏配置 API Key 并连接 Qdrant")
        return

    if not st.session_state.llm_api_key:
        st.warning("👈 请先输入 LLM API Key")
        return

    st.header("📄 上传合同")
    st.caption("💡 先上传要分析的合同文件，然后选择分析类型。基础法律知识已预加载到向量库中。")
    uploaded_files = st.file_uploader(
        "选择合同文件（可多选）",
        type=["pdf", "txt"],
        accept_multiple_files=True,
        help="上传需要审查的合同（PDF 或 TXT 格式，可一次选择多个）",
    )

    if uploaded_files:
        new_files = [f for f in uploaded_files if f.name not in st.session_state.processed_files]
        if new_files:
            with st.spinner(f"正在处理 {len(new_files)} 份文档..."):
                try:
                    knowledge_base = Knowledge(vector_db=st.session_state.vector_db)
                    for f in new_files:
                        ext = os.path.splitext(f.name)[1] or ".pdf"
                        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
                            tmp.write(f.getvalue())
                            tmp_path = tmp.name
                        try:
                            knowledge_base.add_content(path=tmp_path)
                        finally:
                            try:
                                os.unlink(tmp_path)
                            except Exception:
                                pass
                        st.session_state.processed_files.add(f.name)

                    st.session_state.knowledge_base = knowledge_base
                    st.session_state.legal_team = create_legal_team(knowledge_base)
                    st.success(f"✅ {len(new_files)} 份文档已处理，法律团队已就绪！")
                except Exception as e:
                    st.error(f"处理失败: {str(e)}")
                    st.stop()
        else:
            st.success("✅ 所有文档已处理完毕，可以直接分析")

    # ========================
    # 分析选项（在 st.session_state.legal_team 就绪后显示，不会重复）
    # ========================
    if st.session_state.legal_team:
        st.divider()
        st.header("🔍 分析选项")

        col1, col2 = st.columns([3, 2])

        with col1:
            analysis_type = st.selectbox(
                "选择分析类型",
                list(ANALYSIS_CONFIGS.keys()),
                index=0,
            )

        config = ANALYSIS_CONFIGS[analysis_type]
        st.info(f"📋 {config['description']}")
        st.write(f"🤖 参与 Agent: {', '.join(config['agents'])}")

        # 自定义查询输入
        user_query = ""
        if analysis_type == "💭 自定义查询":
            user_query = st.text_area(
                "请输入你的法律问题：",
                placeholder="例如：这份合同中的免责条款是否有效？",
                height=120,
            )

        # ========================
        # 执行分析
        # ========================
        if st.button("🚀 开始分析", use_container_width=True, type="primary"):
            if analysis_type == "💭 自定义查询" and not user_query.strip():
                st.warning("请先输入你的问题")
                st.stop()

            with st.spinner("🤖 法律团队正在分析中，请稍候..."):
                try:
                    # 构建查询
                    if analysis_type != "💭 自定义查询":
                        combined_query = f"""
                        Using the uploaded document as reference:
                        
                        Primary Analysis Task: {config['query']}
                        Focus Areas: {', '.join(config['agents'])}
                        
                        Please search the knowledge base and provide specific references 
                        from the document. 请用中文回答。
                        """
                    else:
                        combined_query = f"""
                        Using the uploaded document as reference:
                        {user_query}
                        
                        Please search the knowledge base and provide specific references 
                        from the document. 请用中文回答。
                        Focus Areas: {', '.join(config['agents'])}
                        """

                    # 第一次分析
                    response = st.session_state.legal_team.run(combined_query)

                    # 显示结果
                    tabs = st.tabs(["📊 详细分析", "📌 关键点", "💡 建议"])

                    with tabs[0]:
                        st.markdown("### 详细分析")
                        content = (
                            response.content
                            if response.content
                            else (
                                response.messages[-1].content
                                if response.messages
                                else ""
                            )
                        )
                        st.markdown(content or "分析完成，无具体输出")

                    with tabs[1]:
                        st.markdown("### 关键点")
                        kp = st.session_state.legal_team.run(
                            f"""Based on this analysis:
                            {response.content}
                            Summarize the key points in bullet points.
                            Focus on: {', '.join(config['agents'])}
                            请用中文回答。
                            """
                        )
                        st.markdown(kp.content or "提取完成")

                    with tabs[2]:
                        st.markdown("### 建议与行动方案")
                        rec = st.session_state.legal_team.run(
                            f"""Based on this analysis:
                            {response.content}
                            What are the key recommendations and best course of action?
                            Provide specific recommendations from: {', '.join(config['agents'])}
                            请用中文回答。
                            """
                        )
                        st.markdown(rec.content or "建议生成完成")

                except Exception as e:
                    st.error(f"分析过程出错: {str(e)}")
                    st.info(
                        "💡 常见问题：\n"
                        "1. API Key 是否正确？\n"
                        "2. DeepSeek 余额是否充足？\n"
                        "3. 网络连接是否正常？"
                    )

    # ---- 底部说明 ----
    st.divider()
    st.caption(
        "⚠️ **免责声明**：本工具仅供学习和参考使用，不构成正式法律意见。"
        "所有分析结果应由合格的法律专业人士复核。"
    )


if __name__ == "__main__":
    main()
