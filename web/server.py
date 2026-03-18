"""
QiyeOS Web Server — FastAPI + Vue 3 SPA

Run:  python -m web.server
      or:  python web/server.py
Visit: http://localhost:8000
"""

import sys
import os

# Ensure project root is on path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
import uvicorn

from config import Config
from core.llm.client import LLMClient
from core.memory.store import MemoryStore
from core.memory.collective import CollectiveMemory
from core.auth.roles import RoleManager
from core.auth.permissions import PermissionManager
from core.auth.policy import PolicyEngine
from core.messaging.bus import MessageBus
from core.agent.registry import AgentRegistry
from core.agent.master import MasterAgent

from agents.customer_service import CustomerServiceAgent
from agents.sales import SalesAgent
from agents.analyst import AnalystAgent
from agents.sentiment import SentimentAgent

from web.routes import router as api_router, inject

from skills import (
    SkillRegistry, WeatherSkill,
    AmapRouteSkill, AmapPOISkill, WebSearchSkill, DateTimeSkill,
)
from core.agent.base import BaseAgent
from core.memory.retriever import HybridRetriever


# ── System Bootstrap ──

def _build_skills() -> SkillRegistry:
    """Register all available skills."""
    sr = SkillRegistry()
    sr.register(WeatherSkill())
    sr.register(AmapRouteSkill())
    sr.register(AmapPOISkill())
    sr.register(WebSearchSkill())
    sr.register(DateTimeSkill())
    return sr


def build_system():
    errors = Config.validate()
    if errors:
        for e in errors:
            print(f"[ERROR] {e}")
        print("\nPlease configure .env file with LLM_API_KEY")
        sys.exit(1)

    llm = LLMClient(api_key=Config.LLM_API_KEY, base_url=Config.LLM_BASE_URL,
                    model=Config.LLM_MODEL, embedding_model=Config.EMBEDDING_MODEL)
    store = MemoryStore(Config.DB_PATH)
    collective = CollectiveMemory(store)
    role_mgr = RoleManager()
    permissions = PermissionManager(role_mgr)
    policy = PolicyEngine()
    bus = MessageBus()
    registry = AgentRegistry()

    # Initialize and inject skills into all agents
    skill_registry = _build_skills()
    BaseAgent.set_skill_registry(skill_registry)
    print(f"[INFO] Registered {len(skill_registry.list_skills())} skills: "
          f"{', '.join(s.name for s in skill_registry.list_skills())}")

    # Initialize hybrid retriever (BM25 + embedding)
    retriever = HybridRetriever(store, llm)
    BaseAgent.set_retriever(retriever)
    print(f"[INFO] Hybrid retriever initialized (BM25 + embedding, model={Config.EMBEDDING_MODEL})")

    common = dict(llm=llm, memory_store=store, collective=collective,
                  permissions=permissions, policy=policy, bus=bus)

    master = MasterAgent(registry=registry, agent_id="master-001", name="主控Agent", role_name="master", **common)
    registry.register(master)

    for cls, aid, name, role in [
        (CustomerServiceAgent, "cs-001", "AI客服", "customer_service"),
        (SalesAgent, "sales-001", "AI销售", "sales"),
        (AnalystAgent, "analyst-001", "AI分析师", "analyst"),
        (SentimentAgent, "sentiment-001", "AI舆情", "customer_service"),
    ]:
        agent = cls(agent_id=aid, name=name, role_name=role, **common)
        registry.register(agent)

    policy.set_rate_limit("cs-001", max_calls=Config.RATE_LIMIT_PER_MINUTE, window_seconds=60)
    policy.set_rate_limit("sales-001", max_calls=Config.RATE_LIMIT_PER_MINUTE, window_seconds=60)
    policy.set_data_isolation("cs-001", allowed={"customer", "support"})
    policy.set_data_isolation("sales-001", allowed={"customer", "sales", "crm"})
    policy.set_data_isolation("sentiment-001", allowed={"public", "social_media"})

    return llm, store, collective, permissions, policy, bus, registry, master, retriever


# ── App Factory ──

def create_app() -> FastAPI:
    llm, store, collective, permissions, policy, bus, registry, master, retriever = build_system()
    inject(registry, llm, store, collective, bus, master, permissions, policy)

    app = FastAPI(title="QiyeOS", docs_url="/api/docs")

    @app.on_event("startup")
    async def _backfill_embeddings():
        """Compute embeddings for any shared memories that don't have one yet."""
        try:
            count = await retriever.backfill_embeddings()
            if count:
                print(f"[INFO] Backfilled embeddings for {count} memories")
        except Exception as e:
            print(f"[WARN] Embedding backfill failed: {e} (will compute on demand)")

    static_dir = os.path.join(PROJECT_ROOT, "static")
    app.mount("/static", StaticFiles(directory=static_dir), name="static")
    app.include_router(api_router)

    @app.get("/")
    async def index():
        return FileResponse(os.path.join(static_dir, "index.html"))

    # SPA fallback — let Vue Router handle all non-API routes
    @app.get("/{path:path}")
    async def spa_fallback(path: str):
        file_path = os.path.join(static_dir, path)
        if os.path.isfile(file_path):
            return FileResponse(file_path)
        return FileResponse(os.path.join(static_dir, "index.html"))

    return app


app = create_app()

def _print_banner():
    CYAN = "\033[36m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    DIM = "\033[2m"
    BOLD = "\033[1m"
    RESET = "\033[0m"

    banner = f"""
{CYAN}{BOLD}
     ██████╗ ██╗██╗   ██╗███████╗ ██████╗ ███████╗
    ██╔═══██╗██║╚██╗ ██╔╝██╔════╝██╔═══██╗██╔════╝
    ██║   ██║██║ ╚████╔╝ █████╗  ██║   ██║███████╗
    ██║▄▄ ██║██║  ╚██╔╝  ██╔══╝  ██║   ██║╚════██║
    ╚██████╔╝██║   ██║   ███████╗╚██████╔╝███████║
     ╚══▀▀═╝ ╚═╝   ╚═╝   ╚══════╝ ╚═════╝ ╚══════╝
{RESET}
    {DIM}Enterprise Agent OS — Multi-Agent Collaboration Platform{RESET}

    {GREEN}▸{RESET} Web UI    {BOLD}http://localhost:8000{RESET}
    {GREEN}▸{RESET} API Docs  {BOLD}http://localhost:8000/api/docs{RESET}
    {GREEN}▸{RESET} Model     {YELLOW}{Config.LLM_MODEL}{RESET}
    {GREEN}▸{RESET} Skills    {YELLOW}{len(BaseAgent._skill_registry.list_skills()) if BaseAgent._skill_registry else 0} loaded{RESET}

    {DIM}Press Ctrl+C to stop{RESET}
"""
    print(banner)


if __name__ == "__main__":
    _print_banner()
    uvicorn.run(app, host="0.0.0.0", port=8000)
