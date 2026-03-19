# QiyeOS — 企业级 Agent 操作系统

> Enterprise-grade Multi-Agent Operating System with Built-in Knowledge Base

QiyeOS 是一个**真实可运行的**多智能体操作系统，集成真实 LLM API、SQLite 持久化数据库、BM25+向量混合检索记忆、技能调用系统、**内置知识库问答系统（RAG）** 和 Web 可视化界面。系统通过主 Agent (LLM) 智能路由和规划 + 子 Agent (LLM) 并行执行的架构，实现了企业中多个 AI 岗位协同工作的全流程。

---

## 核心特性

| 特性 | 说明 |
|------|------|
| **真实 LLM 驱动** | 所有 Agent 通过 OpenAI 兼容 API 调用真实大模型（支持 Qwen / DeepSeek / OpenAI 等） |
| **SQLite 持久化** | 记忆、任务日志、LLM 对话历史、向量嵌入全部持久化，重启不丢失 |
| **BM25+向量混合检索** | 共享记忆使用 BM25 关键词匹配 + Embedding 余弦相似度加权检索 |
| **内置知识库系统** | 完整 RAG 管线（文档解析→三级分块→混合检索→Auto-merge→重排→流式回答），无需外部服务 |
| **技能调用系统** | Agent 可调用 Web 搜索、天气查询、路线规划等外部技能获取实时信息 |
| **智能路由** | Master Agent 自动区分闲聊/信息查询/业务任务，按需调度 |
| **群体记忆机制** | Agent 间通过发布-订阅模式共享知识，LLM 自动决策是否写入共享记忆 |
| **RBAC 权限控制** | 25 种细粒度权限 + 6 种预设角色 + 策略引擎（限流/数据域隔离）+ 审计日志 |
| **多智能体协作** | 主 Agent 用 LLM 分解任务 → 子 Agent 并行执行 → LLM 汇总结果 |
| **Web 可视化界面** | Vue 3 SPA 界面，支持 Agent 独立对话、知识库问答、仪表盘监控、Agent 创建管理 |
| **反幻觉机制** | 多层防护：领域相关性检测、技能调用强制规则、失败时禁止编造 |

---

## 快速开始

### 1. 安装依赖

```bash
cd qiyeos
pip install -r requirements.txt
```

### 2. 配置环境变量

```bash
cp .env.example .env
```

编辑 `.env` 文件：

```ini
# LLM 配置（通义千问示例）
LLM_API_KEY=sk-your-api-key
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_MODEL=qwen-plus

# Embedding（与 LLM 共用 API Key）
EMBEDDING_MODEL=text-embedding-v3

# Tavily 搜索 API（用于 web_search 技能）
TAVILY_API_KEY=tvly-your-key

# 数据库
DB_PATH=qiyeos.db

# Milvus 向量数据库（知识库功能需要）
MILVUS_HOST=127.0.0.1
MILVUS_PORT=19530
MILVUS_COLLECTION=embeddings_collection
EMBEDDING_DIM=1024
```

### 3. 启动 Milvus（知识库功能需要）

```bash
# 使用 Docker 快速启动
docker run -d --name milvus-standalone \
  -p 19530:19530 -p 9091:9091 \
  -v $(pwd)/volumes/milvus:/var/lib/milvus \
  milvusdb/milvus:latest standalone
```

> 若不需要知识库功能，可跳过此步骤。QiyeOS 在 Milvus 未启动时会自动降级，不影响其他功能。

### 4. 启动

**Web 界面模式**（推荐）：

```bash
python web/server.py
```

访问 `http://localhost:8000` 打开 Web 界面。

**终端 CLI 模式**：

```bash
python main.py
```

在终端中直接与 Agent 交互，支持 `/ask`、`/status`、`/memory` 等命令。

---

## Web 界面

### Chat 页面 (`/`)

- **Agent 切换**: 右上角下拉框切换 Agent，每个 Agent 有独立的对话记录
- **定制欢迎页**: 不同 Agent 展示各自的图标、描述和快捷操作示例
- **Markdown 渲染**: 支持标题、加粗、代码、列表等格式
- **Agent 详情面板**: Master 模式下可展开查看各子 Agent 的独立输出

| Agent | 图标 | 专属示例 |
|-------|------|---------|
| Master (自动分发) | 🤖 | 跨域分析、综合报告 |
| AI 经营分析师 | 📊 | 营收分析、风险识别 |
| AI 客服代表 | 💬 | 投诉处理、工单查看 |
| AI 销售分析师 | 💰 | 转化率分析、线索评分 |
| AI 舆情分析师 | 📡 | 舆情监控、负面预警 |
| 自定义 Agent | 🧩 | 根据描述自动生成 |

### 知识库页面 (`/knowledge`) 🆕

企业内部文档问答系统，三标签页布局：

**对话标签页**：
- SSE 流式输出，实时逐字显示回答
- RAG 步骤实时可视化（检索→评分→改写→扩展）
- 点击展开检索详情（来源文档、匹配片段、相关性分数）
- Markdown + 代码高亮渲染
- 支持中途停止生成、新建会话

**文档管理标签页**：
- 拖拽或点击上传 PDF / Word 文档
- 显示已上传文档列表（文件名、向量块数）
- 一键删除文档及其全部向量数据

**会话记录标签页**：
- 历史会话列表（时间、消息数）
- 点击加载历史对话继续提问
- 删除指定会话

### Agents 页面 (`/agents`)

- 创建/编辑/删除自定义 Agent
- AI 自动生成 System Prompt（基于场景描述）
- 权限角色选择和权限明细查看

### Dashboard 页面 (`/dashboard`)

- Agent 状态总览（在线/忙碌/错误）
- Token 消耗统计（按 Agent 细分）
- 共享记忆浏览
- Agent 私有记忆查看（按 Agent 切换）
- 任务执行历史

---

## 知识库系统 (RAG)

### 文档处理管线

上传 PDF 或 Word 文档后，系统自动完成三级分块并写入 Milvus：

```
原始文档
  ↓
  L1 父块 (≈1200 字符)  ─┐
  L2 子块 (≈600 字符)   ─┤→ 存入 ParentChunkStore (JSON)
  L3 叶块 (≈300 字符)   ─┘→ Dense + Sparse 向量化 → Milvus
```

- **Dense 向量**: 通过 Embedding API 生成，用于语义相似度检索
- **Sparse 向量**: BM25 算法生成，用于关键词精确匹配
- **混合检索**: RRF 融合排序（Reciprocal Rank Fusion）

### RAG 查询管线（LanGraph 状态机）

```
用户提问
  ↓
混合检索 (Milvus hybrid_search)
  ↓
相关性评分 (LLM 逐块打分)
  ↓
  ├─ 足够相关 → Auto-merge (叶块→父块/祖块) → 生成回答
  └─ 不足 → 查询改写 (Step-Back + HyDE) → 扩展检索 → 生成回答
```

### Auto-merge 机制

同一父块下命中叶块数 ≥ `AUTO_MERGE_THRESHOLD`（默认 2）时，自动用父块替代，提供更完整的上下文：

```
L3 叶块A ─┐
L3 叶块B ─┤ → 同属 L2 父块 → 替换为 L2 父块（更多上下文）
L3 叶块C ─┘
```

### 查询改写策略

- **Step-Back Prompting**: 将具体问题抽象为更宏观的通用问题，扩大检索范围
- **HyDE (假设文档嵌入)**: 先生成假设性答案，用其向量检索语义相近的真实内容

### Reranking（可选）

配置 `RERANK_MODEL` 和 `RERANK_BINDING_HOST` 启用 Jina 或其他重排序服务，对检索结果精排后再生成回答。

### 知识库相关 API

```
POST   /api/kb/chat/stream           # SSE 流式对话（核心）
POST   /api/kb/chat                  # 非流式对话（备用）
GET    /api/kb/sessions/{user_id}    # 列出用户会话
GET    /api/kb/sessions/{user_id}/{session_id}  # 获取会话消息
DELETE /api/kb/sessions/{user_id}/{session_id}  # 删除会话
GET    /api/kb/documents             # 列出已上传文档
POST   /api/kb/documents/upload      # 上传文档（PDF/Word）
DELETE /api/kb/documents/{filename}  # 删除文档
POST   /api/kb/retrieve              # 纯检索接口（供 skill 调用）
```

---

## 技能系统 (Skills)

Agent 通过 `[SKILL_CALL]` 格式调用外部技能获取实时信息。LLM 自动识别用户意图并选择合适的技能。

| 技能 | 名称 | 说明 | 数据源 |
|------|------|------|--------|
| 🔍 Web 搜索 | `web_search` | 新闻、热点、知识搜索，支持 `topic=news/general` | Tavily Search API |
| 🌤️ 天气查询 | `weather` | 全球城市实时天气和3天预报，支持中文城市名 | Open-Meteo (免费) |
| 🗺️ 路线规划 | `amap_route` | 驾车/步行/公交路线规划 | 高德地图 API |
| 📍 POI 搜索 | `amap_poi` | 周边地点、餐厅、商场搜索 | 高德地图 API |
| 🕐 时间查询 | `datetime` | 当前日期时间、时区转换 | 系统时钟 |
| 📚 知识库检索 | `rag_knowledge` | 从企业内部文档检索相关内容 | 本地 Milvus |

### 技能调用流程

```
用户: "今天AI领域有什么新闻？"
  ↓
LLM 识别意图 → 生成 [SKILL_CALL]
  ↓
系统执行 web_search(query="AI latest news today", topic="news", days=1)
  ↓
Tavily API 返回搜索结果
  ↓
LLM 基于搜索结果组织中文回答
```

### 技能配置

| 技能 | 环境变量 | 获取方式 |
|------|----------|---------|
| web_search | `TAVILY_API_KEY` | https://app.tavily.com (免费 1000次/月) |
| weather | 无需配置 | Open-Meteo 免费 API |
| amap_route / amap_poi | `AMAP_API_KEY` | 高德开放平台 |
| datetime | 无需配置 | 系统内置 |
| rag_knowledge | 需要 Milvus 运行 | 本地部署 |

---

## 记忆系统

### 记忆类型

| 类型 | 作用域 | 说明 |
|------|--------|------|
| **私有记忆** | 单个 Agent | Agent 自己的工作日志，只有自己可读 |
| **共享记忆** | 所有 Agent | LLM 判断有跨团队价值的洞察才写入 |

### 混合检索 (BM25 + Embedding)

共享记忆使用混合检索，取代传统的关键词匹配：

```
查询 → ┬─ BM25 (jieba 分词) ──→ 关键词得分 (权重 0.3)
       └─ Embedding (API) ──→ 余弦相似度 (权重 0.7)
                                 ↓
                            加权排序 → Top-K 结果
```

- **BM25**: 适合精确关键词匹配（如"退款率"、"客户投诉"）
- **Embedding**: 适合语义理解（如"售后问题"匹配到"退货纠纷"）
- 向量存储在 SQLite BLOB 字段，启动时自动补全缺失的 embedding

### 共享记忆写入策略

LLM 自动判断是否值得写入共享记忆，严格过滤：

- ✅ 写入：具体的业务风险/异常、跨部门有影响的结论、可复用的解决方案
- ❌ 不写入：闲聊、新闻搬运、执行计划、笼统建议

---

## 智能路由

Master Agent 使用 LLM 进行三层路由：

```
用户输入
  ↓
路由判断 (LLM)
  ├─ "chat" → Master 直接回答（闲聊、查天气、查新闻、简单问答）
  │             └─ 可调用技能获取实时信息
  └─ "task" → 任务分解 → 分派给专业 Agent 并行执行 → LLM 汇总
                └─ 适用于：业务分析、数据报告、跨部门协作
```

### 反幻觉机制

系统多层防护，防止 LLM 编造信息：

1. **领域相关性检测** (`is_domain_relevant`): 只有匹配领域关键词时才注入业务数据
2. **技能调用强制规则**: 新闻/天气等实时信息必须调技能，不能自行回答
3. **失败反馈**: 技能调用失败时明确告知 LLM "不要编造"
4. **通用规则注入**: 所有 Agent 的 system prompt 中统一注入禁止编造规则
5. **当前时间注入**: 自动注入真实日期时间，防止日期幻觉

---

## 系统架构

```
                ┌────────────────────────────────────────────────────┐
                │               Web 界面 (Vue 3 SPA)                │
                │  Chat │ 知识库(RAG) │ Agents CRUD │ Dashboard     │
                └─────────────────────────┬──────────────────────────┘
                                          │ Fetch API / SSE
                ┌─────────────────────────▼──────────────────────────┐
                │              FastAPI Backend (:8000)               │
                │      /api/*  (Agent/Memory)                        │
                │      /api/kb/* (Knowledge Base RAG)                │
                └──────────────────────┬─────────────────────────────┘
                                       │
      ┌────────────────────────────────┼──────────────────────────────┐
      │                       Agent 框架                              │
      │  ┌─────────────────────────────────────────────────────────┐  │
      │  │                    Master Agent                         │  │
      │  │  路由(chat/task) → 规划(LLM) → 调度 → 聚合(LLM)        │  │
      │  └──────────┬──────────┬──────────┬────────────────────────┘  │
      │             │          │          │                            │
      │    ┌────────▼──┐ ┌────▼─────┐ ┌──▼────────┐                  │
      │    │ AI 客服 💬│ │ AI 销售 💰│ │ AI 分析 📊│  ...更多         │
      │    └───────────┘ └──────────┘ └───────────┘                  │
      └────────────────────────────────────────────────────────────┘
                    │                │                │
      ┌─────────────▼──────┐  ┌─────▼──────────┐  ┌──▼──────────────┐
      │   技能系统 (Skills) │  │  记忆系统       │  │  知识库 (RAG)   │
      │ web_search│weather │  │ SQLite + BM25  │  │ LanGraph 状态机 │
      │ amap_route│datetime│  │ + Embedding    │  │ Milvus 混合检索 │
      │ rag_knowledge       │  │                │  │ Auto-merge      │
      └────────────────────┘  └────────────────┘  └─────────────────┘
                    │                │                │
      ┌─────────────▼────┐  ┌───────▼────────┐  ┌───▼──────────────┐
      │ 外部 API          │  │  LLM API       │  │  Milvus          │
      │ Tavily/Open-      │  │ Qwen/DeepSeek/ │  │  向量数据库      │
      │ Meteo/高德        │  │ OpenAI/本地    │  │  (Docker)        │
      └───────────────────┘  └────────────────┘  └──────────────────┘
```

---

## 项目结构

```
qiyeos/
├── main.py                        # 终端 CLI 入口
├── config.py                      # 配置管理（从 .env 加载）
├── .env                           # 环境变量
├── requirements.txt               # Python 依赖
│
├── core/                          # 核心框架层
│   ├── llm/
│   │   └── client.py              #   OpenAI 兼容 API + Embedding API
│   │
│   ├── memory/
│   │   ├── store.py               #   SQLite 持久化 (memories + task_logs + conversations)
│   │   ├── collective.py          #   群体记忆 (发布/订阅)
│   │   └── retriever.py           #   BM25 + Embedding 混合检索
│   │
│   ├── auth/
│   │   ├── roles.py               #   25种权限 + 6种角色
│   │   ├── permissions.py         #   权限管理 + 审计日志
│   │   └── policy.py              #   限流 + 数据域隔离
│   │
│   ├── agent/
│   │   ├── base.py                #   BaseAgent (LLM + 记忆 + 技能 + 消息)
│   │   ├── master.py              #   MasterAgent (路由 + 规划 + 调度 + 聚合)
│   │   ├── worker.py              #   WorkerAgent (LLM执行)
│   │   └── registry.py            #   Agent 注册中心
│   │
│   └── messaging/
│       ├── bus.py                  #   异步消息总线
│       └── models.py              #   消息模型
│
├── agents/                        # 业务 Agent
│   ├── customer_service.py        #   AI客服
│   ├── sales.py                   #   AI销售
│   ├── analyst.py                 #   AI分析师
│   ├── sentiment.py               #   AI舆情
│   ├── knowledge.py               #   AI知识库助手
│   └── custom.py                  #   自定义 Agent
│
├── knowledge/                     # 知识库 RAG 子系统
│   ├── __init__.py
│   ├── schemas.py                 #   Pydantic 数据模型
│   ├── document_loader.py         #   PDF/Word 解析 + 三级分块
│   ├── embedding.py               #   Dense + Sparse (BM25) 向量生成
│   ├── milvus_client.py           #   Milvus 集合管理 & 混合检索
│   ├── milvus_writer.py           #   文档向量化写入
│   ├── parent_chunk_store.py      #   L1/L2 父块 JSON 存储
│   ├── rag_pipeline.py            #   LanGraph RAG 状态机
│   ├── rag_utils.py               #   混合检索、重排、查询改写
│   ├── tools.py                   #   search_knowledge_base LangChain 工具
│   └── agent.py                   #   LangChain Agent + 会话存储
│
├── skills/                        # 技能系统
│   ├── base.py                    #   BaseSkill 接口
│   ├── registry.py                #   技能注册 + LLM prompt 注入 + 调用解析
│   ├── web_search/                #   Web 搜索 (Tavily API)
│   ├── weather/                   #   天气查询 (Open-Meteo)
│   ├── amap_route/                #   路线规划 (高德)
│   ├── amap_poi/                  #   POI 搜索 (高德)
│   ├── datetime/                  #   日期时间
│   └── rag_knowledge/             #   知识库检索（调用本地 RAG 管线）
│
├── data/
│   ├── loader.py                  #   业务数据加载 + 领域相关性检测
│   ├── documents/                 #   上传的原始文档（PDF/Word）
│   ├── parent_chunks.json         #   L1/L2 父块存储
│   └── kb_conversations.json      #   知识库会话历史
│
├── web/
│   ├── server.py                  #   FastAPI 应用 + 系统引导（Web 入口）
│   ├── routes.py                  #   Agent/Memory API 路由
│   └── kb_routes.py               #   知识库 /api/kb/* API 路由
│
└── static/                        # 前端
    ├── index.html                 #   CDN: Vue 3 + marked.js + highlight.js
    ├── css/style.css              #   暗色主题设计系统 + 知识库页面样式
    └── js/app.js                  #   Vue 3 SPA (Chat/Knowledge/Agents/Dashboard)
```

---

## 数据库 Schema

SQLite 数据库 (`qiyeos.db`) 包含 3 张表:

### memories — Agent 记忆

| 字段 | 类型 | 说明 |
|------|------|------|
| key | TEXT | 记忆键 |
| value | TEXT | 记忆内容 |
| agent_id | TEXT | 归属 Agent |
| scope | TEXT | private / shared / global |
| tags | TEXT (JSON) | 标签数组 |
| embedding | BLOB | 向量嵌入 (float32) |
| ttl | REAL | 过期秒数 (NULL=永久) |

### task_logs — 任务执行日志

| 字段 | 类型 | 说明 |
|------|------|------|
| task_id | TEXT | 任务 ID |
| agent_id | TEXT | 执行 Agent |
| description | TEXT | 任务描述 |
| status | TEXT | pending/running/completed/failed |
| result | TEXT | 执行结果 |
| parent_task_id | TEXT | 父任务 ID（支持任务树） |

### conversations — LLM 对话历史

| 字段 | 类型 | 说明 |
|------|------|------|
| agent_id | TEXT | Agent ID |
| role | TEXT | user / assistant / system |
| content | TEXT | 消息内容 |
| task_id | TEXT | 关联任务 |

---

## 权限系统

### 6 种预设角色

| 角色 | 数据访问 | 核心权限 |
|------|---------|---------|
| **master** | 全部 | 25 种全部权限 |
| **analyst** | 全部数据域 | 读写 + 全局读 + Dashboard |
| **customer_service** | 客户数据 | 读写 + 执行 + 消息 |
| **sales** | 客户/销售数据 | 读写 + 执行 + 消息 |
| **worker** | 无数据域 | 基础读写 + 执行 + 消息 |
| **viewer** | 只读 | 只读访问 |

### 策略引擎

- **限流**: 每个 Agent 可设独立 QPS 限制
- **数据域隔离**: Agent 只能访问授权的业务数据域
- **审计日志**: 所有权限检查均留记录，支持回溯

---

## 支持的 LLM 提供商

任何 OpenAI 兼容 API 均可使用:

| 提供商 | base_url | 推荐模型 |
|--------|----------|---------|
| 通义千问 | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| Moonshot | `https://api.moonshot.cn/v1` | `moonshot-v1-8k` |
| 本地 Ollama | `http://localhost:11434/v1` | `qwen2.5` |

---

## 扩展

### 添加新 Agent

```python
# agents/my_agent.py
from core.agent.worker import WorkerAgent

class MyAgent(WorkerAgent):
    SYSTEM_PROMPT = """你是...的专家Agent..."""

    async def _do_work(self, task_description: str, task_id: str = "", **kwargs) -> dict:
        response = await self.think(task_description, task_id=task_id)
        await self.remember(
            key=f"insight_{self._task_counter}",
            value=response[:500],
            scope="private",
            tags=["my_domain"],
        )
        return {"output": response, "agent": self.agent_id}
```

也可以通过 Web 界面 `/agents` 页面直接创建自定义 Agent，无需编写代码。

### 添加新技能

```python
# skills/my_skill/__init__.py
from skills.base import BaseSkill

class MySkill(BaseSkill):
    name = "my_skill"
    description = "技能描述（LLM 根据此描述决定何时调用）"
    parameters = [
        {"name": "query", "description": "参数说明", "required": True},
    ]

    async def execute(self, query: str = "", **kwargs) -> str:
        # 调用外部 API 或执行逻辑
        return "结果文本（返回给 LLM 进行组织回答）"
```

在 `web/server.py` 的 `_build_skills()` 中注册即可。

### 扩展知识库 RAG 配置

通过 `.env` 调整 RAG 行为，无需修改代码：

```ini
# 调整 Auto-merge 灵敏度（命中多少叶块触发合并）
AUTO_MERGE_THRESHOLD=2

# 启用/禁用 Auto-merge
AUTO_MERGE_ENABLED=true

# 使用独立的文档评分模型（不填则与 LLM_MODEL 相同）
GRADE_MODEL=qwen-turbo

# 启用 Jina 重排序（提升精度，增加延迟）
RERANK_MODEL=jina-reranker-v2-base-multilingual
RERANK_BINDING_HOST=https://api.jina.ai/v1
RERANK_API_KEY=jina-your-key
```

---

## 技术栈

| 层面 | 技术 |
|------|------|
| 后端框架 | FastAPI + Uvicorn |
| LLM 调用 | OpenAI Python SDK (兼容模式) |
| 向量嵌入 | OpenAI Embedding API (兼容任意提供商) |
| Agent RAG 框架 | LangChain + LanGraph |
| 混合检索 | Milvus (HNSW Dense + Sparse Inverted Index) + RRF 融合 |
| 共享记忆检索 | rank-bm25 + numpy + jieba |
| 数据库 | SQLite (WAL 模式) |
| 前端 | Vue 3 + Vue Router 4 (CDN, 无构建) |
| Markdown 渲染 | marked.js + highlight.js |
| HTTP 客户端 | httpx (异步) |

---

## License

MIT
