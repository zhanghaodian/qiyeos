"""
Dashboard Monitor — real-time visualization of agent activities.

Uses the `rich` library for terminal-based pretty output.
"""

from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.tree import Tree
from rich.text import Text
from rich import box

from ..agent.registry import AgentRegistry
from ..auth.permissions import PermissionManager
from ..messaging.bus import MessageBus
from ..memory.collective import CollectiveMemory


class Dashboard:
    """Terminal-based dashboard for the Agent OS."""

    def __init__(
        self,
        registry: AgentRegistry,
        permissions: PermissionManager,
        bus: MessageBus,
        collective: CollectiveMemory,
    ):
        self.registry = registry
        self.permissions = permissions
        self.bus = bus
        self.collective = collective
        self.console = Console()

    def show_banner(self):
        banner = Text()
        banner.append("╔══════════════════════════════════════════╗\n", style="bold cyan")
        banner.append("║       企业级 Agent OS — QiyeOS          ║\n", style="bold cyan")
        banner.append("║   Enterprise Agent Operating System     ║\n", style="bold cyan")
        banner.append("╚══════════════════════════════════════════╝", style="bold cyan")
        self.console.print(banner)
        self.console.print()

    def show_agents(self):
        table = Table(
            title="Agent 状态面板",
            box=box.ROUNDED,
            show_lines=True,
        )
        table.add_column("Agent ID", style="cyan", min_width=15)
        table.add_column("名称", style="white", min_width=12)
        table.add_column("角色", style="yellow", min_width=12)
        table.add_column("状态", min_width=8)
        table.add_column("任务数", justify="center", min_width=8)

        for agent in self.registry.list_agents():
            info = agent.get_status_info()
            status_style = {
                "idle": "green",
                "busy": "yellow",
                "error": "red",
                "stopped": "dim",
            }.get(info["status"], "white")

            table.add_row(
                info["agent_id"],
                info["name"],
                info["role"],
                f"[{status_style}]{info['status']}[/{status_style}]",
                str(info["total_tasks"]),
            )

        self.console.print(table)
        self.console.print()

    def show_memory_stats(self):
        memories = self.collective.recall()
        history = self.collective.get_history()

        table = Table(title="共享记忆池", box=box.SIMPLE_HEAVY)
        table.add_column("Key", style="cyan", min_width=25)
        table.add_column("Agent", style="yellow", min_width=15)
        table.add_column("Tags", style="green", min_width=20)
        table.add_column("Value (truncated)", min_width=30)

        for mem in memories[-10:]:  # show last 10
            value_short = mem.value[:60] + "..." if len(mem.value) > 60 else mem.value
            table.add_row(
                mem.key,
                mem.agent_id,
                ", ".join(mem.tags),
                value_short,
            )

        self.console.print(table)
        self.console.print(f"  Total shared memories: {len(memories)} | Events: {len(history)}")
        self.console.print()

    def show_message_stats(self):
        history = self.bus.get_history()
        panel_content = (
            f"Total messages: {self.bus.message_count}\n"
        )
        if history:
            panel_content += "\nRecent messages:\n"
            for msg in history[-5:]:
                panel_content += f"  {msg}\n"

        self.console.print(Panel(panel_content, title="消息总线", border_style="blue"))
        self.console.print()

    def show_audit_log(self, limit: int = 10):
        denied = self.permissions.get_denied_entries(limit)
        if not denied:
            self.console.print(Panel(
                "[green]No denied permissions — all access authorized[/green]",
                title="权限审计日志",
                border_style="green",
            ))
        else:
            table = Table(title="权限审计 — 拒绝记录", box=box.SIMPLE)
            table.add_column("Agent", style="red")
            table.add_column("Action", style="yellow")
            table.add_column("Permission", style="white")
            table.add_column("Reason", style="dim")

            for entry in denied[-limit:]:
                table.add_row(
                    entry.agent_id,
                    entry.action,
                    entry.permission,
                    entry.reason,
                )
            self.console.print(table)

        self.console.print()

    def show_task_results(self, results: dict):
        tree = Tree("[bold]任务执行结果[/bold]")

        task_node = tree.add(f"[cyan]Task: {results.get('task', 'N/A')}[/cyan]")
        task_node.add(f"Subtasks: {results.get('total_subtasks', 0)}")
        task_node.add(f"[green]Succeeded: {results.get('succeeded', 0)}[/green]")
        task_node.add(f"[red]Failed: {results.get('failed', 0)}[/red]")

        if results.get("results"):
            results_node = tree.add("[bold]Results[/bold]")
            for r in results["results"]:
                agent = r.get("agent", "unknown")
                output = r.get("result", {}).get("output", str(r.get("result", "")))
                output_short = output[:80] + "..." if len(output) > 80 else output
                results_node.add(f"[yellow]{agent}[/yellow]: {output_short}")

        if results.get("summary"):
            tree.add(f"[bold green]Summary:[/bold green] {results['summary'][:120]}")

        self.console.print(Panel(tree, border_style="cyan"))
        self.console.print()

    def show_full_dashboard(self, task_results: dict | None = None):
        self.show_banner()
        self.show_agents()
        self.show_memory_stats()
        self.show_message_stats()
        self.show_audit_log()
        if task_results:
            self.show_task_results(task_results)
