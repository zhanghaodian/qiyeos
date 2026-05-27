"""
QiyeOS — Enterprise Agent Operating System

Real interactive system with:
- LLM-powered agents (OpenAI-compatible API)
- SQLite persistent memory, task logs, conversation history
- RBAC permission control
- Inter-agent messaging
- Non-blocking terminal: tasks run in background, commands always responsive
"""

import asyncio
import sys
import os
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from rich.console import Console
from rich.panel import Panel
from rich.markdown import Markdown
from rich.live import Live
from rich.spinner import Spinner
from rich.text import Text

from config import Config
from core.llm.client import LLMClient
from core.memory.store import MemoryStore
from core.memory.collective import CollectiveMemory
from core.auth.roles import RoleManager
from core.auth.permissions import PermissionManager
from core.auth.policy import PolicyEngine
from core.messaging.bus import MessageBus
from core.agent.registry import AgentRegistry
from core.agent.base import BaseAgent
from core.memory.compressor import ConversationCompressor
from core.agent.master import MasterAgent
from core.dashboard.monitor import Dashboard
from core.skills.manager import build_default_skill_manager

from agents.customer_service import CustomerServiceAgent
from agents.sales import SalesAgent
from agents.analyst import AnalystAgent
from agents.sentiment import SentimentAgent


console = Console()


# ── Background task tracking ──

class TaskTracker:
    """Tracks background tasks and stores results for later viewing."""

    def __init__(self):
        self._running: dict[int, asyncio.Task] = {}
        self._results: list[dict] = []
        self._counter = 0

    def submit(self, coro, description: str) -> int:
        self._counter += 1
        task_num = self._counter
        task = asyncio.create_task(self._wrap(task_num, description, coro))
        self._running[task_num] = task
        return task_num

    async def _wrap(self, task_num: int, description: str, coro):
        start = time.time()
        try:
            result = await coro
            elapsed = time.time() - start
            self._results.append({
                "id": task_num, "description": description,
                "status": "completed", "result": result, "elapsed": elapsed,
            })
            # Print notification
            console.print(f"\n[bold green]Task #{task_num} 完成[/bold green] ({elapsed:.1f}s): {description[:50]}")
            self._print_result(result)
            console.print("[bold cyan]QiyeOS[/bold cyan]: ", end="")
        except Exception as e:
            elapsed = time.time() - start
            self._results.append({
                "id": task_num, "description": description,
                "status": "failed", "error": str(e), "elapsed": elapsed,
            })
            console.print(f"\n[bold red]Task #{task_num} 失败[/bold red] ({elapsed:.1f}s): {e}")
            console.print("[bold cyan]QiyeOS[/bold cyan]: ", end="")
        finally:
            self._running.pop(task_num, None)

    def _print_result(self, result: dict):
        if isinstance(result, dict) and "summary" in result:
            # Master agent result
            console.print(Panel(
                Markdown(result["summary"]),
                title=f"任务完成 ({result.get('succeeded', 0)}/{result.get('total_subtasks', 0)} 成功)",
                border_style="green" if result.get("failed", 0) == 0 else "yellow",
            ))
            for r in result.get("results", []):
                agent_name = r.get("agent_name", r.get("agent", "unknown"))
                output = r.get("result", {}).get("output", "")
                if output:
                    console.print(Panel(
                        Markdown(output[:2000]),
                        title=f"{agent_name} 详细输出",
                        border_style="dim",
                    ))
            for err in result.get("errors", []):
                console.print(f"[red]Error from {err.get('agent', 'unknown')}: {err.get('error')}[/red]")
        elif isinstance(result, dict) and "output" in result:
            # Single agent result
            console.print(Panel(
                Markdown(result["output"]),
                title="Agent 回复",
                border_style="cyan",
            ))

    @property
    def running_count(self) -> int:
        return len(self._running)

    def get_running(self) -> list[tuple[int, str]]:
        return [(num, t.get_name()) for num, t in self._running.items()]

    def get_recent_results(self, limit: int = 10) -> list[dict]:
        return self._results[-limit:]


# ── System setup ──

def build_system() -> tuple:
    errors = Config.validate()
    if errors:
        for e in errors:
            console.print(f"[red]Config Error: {e}[/red]")
        console.print("\n[yellow]Please copy .env.example to .env and fill in your API key:[/yellow]")
        console.print("  cp .env.example .env\n")
        sys.exit(1)

    llm = LLMClient(
        api_key=Config.LLM_API_KEY,
        base_url=Config.LLM_BASE_URL,
        model=Config.LLM_MODEL,
    )
    store = MemoryStore(Config.DB_PATH)
    collective = CollectiveMemory(store)
    role_mgr = RoleManager()
    permissions = PermissionManager(role_mgr)
    policy = PolicyEngine()
    bus = MessageBus()
    registry = AgentRegistry()

    skill_manager = build_default_skill_manager(
        workspace=Path(os.path.dirname(os.path.abspath(__file__))),
        extra_dirs=[Path(p) for p in Config.SKILLS_EXTRA_DIRS],
    )
    BaseAgent.set_skill_manager(skill_manager)
    BaseAgent.set_compressor(ConversationCompressor())

    return llm, store, collective, role_mgr, permissions, policy, bus, registry


def create_agents(llm, store, collective, permissions, policy, bus, registry):
    common = dict(
        llm=llm, memory_store=store, collective=collective,
        permissions=permissions, policy=policy, bus=bus,
    )

    master = MasterAgent(
        registry=registry,
        agent_id="master-001", name="主控Agent", role_name="master",
        **common,
    )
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

    return master


HELP_TEXT = """
[bold]可用命令:[/bold]
  [cyan]<任意文本>[/cyan]     → 后台提交任务，Master Agent 自动分解并调度（不阻塞终端）
  [cyan]/ask <agent> <问题>[/cyan] → 后台向指定Agent提问 (cs/sales/analyst/sentiment)
  [cyan]/compact [agent][/cyan]   → 主动压缩当前会话历史（可选指定 agent: cs/sales/analyst/sentiment）
  [cyan]/wait[/cyan]          → 等待所有后台任务完成
  [cyan]/jobs[/cyan]          → 查看正在运行的后台任务
  [cyan]/results[/cyan]       → 查看最近的任务结果
  [cyan]/status[/cyan]        → 查看所有 Agent 状态
  [cyan]/memory[/cyan]        → 查看共享记忆池
  [cyan]/messages[/cyan]      → 查看消息总线
  [cyan]/audit[/cyan]         → 查看权限审计日志
  [cyan]/history[/cyan]       → 查看任务执行历史（数据库）
  [cyan]/help[/cyan]          → 显示帮助
  [cyan]/quit[/cyan]          → 退出
"""

AGENT_MAP = {
    "cs": "cs-001",
    "sales": "sales-001",
    "analyst": "analyst-001",
    "sentiment": "sentiment-001",
}


def _print_compact_result(console, agent_name: str, result: dict) -> None:
    """Print a compact operation result to the console."""
    if not result["compressed"]:
        reason = result.get("skipped_reason", "")
        console.print(f"[yellow]未压缩 ({agent_name}): {reason}[/yellow]")
        return
    before = result["total_tokens"]
    compressed = result["compressed_count"]
    kept = result["msg_count"] - compressed
    after_est = before - int(before * (compressed / result["msg_count"]))
    ratio = compressed / result["msg_count"] * 100
    console.print(
        f"[green]✓ 压缩完成 ({agent_name})[/green]  "
        f"[dim]{result['msg_count']} 条消息 (~{before} tokens) → "
        f"压缩了前 {compressed} 条 ({ratio:.0f}%)，保留后 {kept} 条，"
        f"估算节省 ~{before - after_est} tokens[/dim]"
    )


async def async_input(prompt_text: str) -> str:
    """Non-blocking input that doesn't freeze the event loop."""
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, lambda: console.input(prompt_text))


async def main():
    llm, store, collective, role_mgr, permissions, policy, bus, registry = build_system()
    master = create_agents(llm, store, collective, permissions, policy, bus, registry)
    dashboard = Dashboard(registry, permissions, bus, collective)
    tracker = TaskTracker()
    cli_session_id = f"cli_master_{int(time.time())}"
    cli_agent_sessions = {
        key: f"cli_{key}_{int(time.time())}"
        for key in AGENT_MAP
    }

    dashboard.show_banner()
    console.print(f"[dim]LLM: {Config.LLM_BASE_URL} / {Config.LLM_MODEL}[/dim]")
    console.print(f"[dim]DB:  {Config.DB_PATH}[/dim]\n")
    dashboard.show_agents()
    console.print(HELP_TEXT)

    while True:
        try:
            # Show running task count in prompt
            running = tracker.running_count
            prompt_suffix = f" [dim]({running} running)[/dim]" if running > 0 else ""
            user_input = await async_input(f"\n[bold cyan]QiyeOS[/bold cyan]{prompt_suffix}: ")
        except (KeyboardInterrupt, EOFError):
            break

        user_input = user_input.strip()
        if not user_input:
            continue

        # ── Commands ──
        if user_input in ("/quit", "/exit", "/q"):
            if tracker.running_count > 0:
                console.print(f"[yellow]Still {tracker.running_count} task(s) running. Waiting...[/yellow]")
                await asyncio.gather(*[t for t in tracker._running.values()])
            break

        elif user_input == "/help":
            console.print(HELP_TEXT)

        elif user_input == "/status":
            dashboard.show_agents()

        elif user_input == "/memory":
            dashboard.show_memory_stats()

        elif user_input == "/messages":
            dashboard.show_message_stats()

        elif user_input == "/audit":
            dashboard.show_audit_log(limit=20)

        elif user_input == "/jobs":
            if tracker.running_count == 0:
                console.print("[dim]No running tasks.[/dim]")
            else:
                console.print(f"[yellow]Running tasks: {tracker.running_count}[/yellow]")
                for num, _ in tracker.get_running():
                    console.print(f"  Task #{num}")

        elif user_input == "/results":
            results = tracker.get_recent_results(5)
            if not results:
                console.print("[dim]No results yet.[/dim]")
            else:
                for r in results:
                    status_style = "green" if r["status"] == "completed" else "red"
                    console.print(
                        f"  [bold]#{r['id']}[/bold] [{status_style}]{r['status']}[/{status_style}] "
                        f"({r['elapsed']:.1f}s) {r['description'][:50]}"
                    )

        elif user_input == "/wait":
            if tracker.running_count == 0:
                console.print("[dim]No running tasks to wait for.[/dim]")
            else:
                console.print(f"[yellow]Waiting for {tracker.running_count} task(s)...[/yellow]")
                await asyncio.gather(*[t for t in tracker._running.values()])
                console.print("[green]All tasks completed.[/green]")

        elif user_input == "/history":
            tasks = store.get_task_history(limit=20)
            if not tasks:
                console.print("[dim]No task history yet.[/dim]")
            else:
                from rich.table import Table
                from rich import box
                table = Table(title="Task History", box=box.SIMPLE)
                table.add_column("Task ID", style="cyan", max_width=30)
                table.add_column("Agent", style="yellow")
                table.add_column("Status")
                table.add_column("Description", max_width=40)
                for t in tasks:
                    status_style = {"completed": "green", "failed": "red", "running": "yellow"}.get(t["status"], "white")
                    table.add_row(
                        t["task_id"], t["agent_id"],
                        f"[{status_style}]{t['status']}[/{status_style}]",
                        (t["description"][:40] + "...") if len(t["description"]) > 40 else t["description"],
                    )
                console.print(table)

        elif user_input.startswith("/compact"):
            arg = user_input[8:].strip()  # optional agent key after "/compact"
            compressor = master._compressor
            if not compressor:
                console.print("[yellow]Context compression is not enabled.[/yellow]")
            elif arg:
                # Compress a specific agent's session
                agent_id = AGENT_MAP.get(arg)
                if not agent_id:
                    console.print(f"[yellow]Unknown agent: {arg}. Use: cs/sales/analyst/sentiment[/yellow]")
                else:
                    agent = registry.get(agent_id)
                    session_id = cli_agent_sessions.get(arg)
                    console.print(f"[dim]正在压缩 {agent.name} 的会话历史...[/dim]")
                    result = await compressor.compress_if_needed(
                        agent_id, session_id, store, llm, force=True
                    )
                    _print_compact_result(console, agent.name, result)
            else:
                # Compress master session
                console.print("[dim]正在压缩 Master 会话历史...[/dim]")
                result = await compressor.compress_if_needed(
                    "master-001", cli_session_id, store, llm, force=True
                )
                _print_compact_result(console, "Master Agent", result)

        elif user_input.startswith("/ask "):
            parts = user_input[5:].strip().split(" ", 1)
            if len(parts) < 2:
                console.print("[yellow]Usage: /ask <agent> <question>[/yellow]")
                console.print("[dim]Agents: cs, sales, analyst, sentiment[/dim]")
            else:
                agent_key, question = parts
                agent_id = AGENT_MAP.get(agent_key)
                if not agent_id:
                    console.print(f"[red]Unknown agent: {agent_key}. Use: cs/sales/analyst/sentiment[/red]")
                else:
                    agent = registry.get(agent_id)
                    if agent:
                        console.print(f"[dim]Task submitted to {agent.name} (background)...[/dim]")
                        tracker.submit(
                            agent.execute(question, session_id=cli_agent_sessions[agent_key]),
                            f"/ask {agent_key}: {question[:40]}",
                        )
                    else:
                        console.print(f"[red]Agent {agent_id} not found[/red]")

        elif user_input.startswith("/"):
            console.print(f"[yellow]Unknown command: {user_input}. Type /help for help.[/yellow]")

        else:
            # Submit task to master agent in background
            console.print(f"[dim]Task submitted to Master Agent (background)...[/dim]")
            tracker.submit(master.execute(user_input, session_id=cli_session_id), user_input[:50])

    store.close()
    console.print("\n[bold green]QiyeOS 已退出。[/bold green]")


if __name__ == "__main__":
    asyncio.run(main())
