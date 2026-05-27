"""
Session snapshots and runtime tools for progressive skill loading.
"""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .loader import SkillDefinition, SkillLoader


@dataclass
class SkillSnapshot:
    key: str
    created_at: float
    skills: list[SkillDefinition]

    def get(self, name: str) -> SkillDefinition | None:
        return next((skill for skill in self.skills if skill.name == name), None)


class SkillManager:
    """Keeps per-session skill snapshots and exposes progressive runtime tools."""

    READ_TOOL = "read_skill"
    LIST_TOOL = "list_skills"
    SHELL_TOOL = "run_shell"

    def __init__(self, loader: SkillLoader, max_doc_chars: int = 16000,
                 max_shell_output_chars: int = 12000):
        self.loader = loader
        self.max_doc_chars = max_doc_chars
        self.max_shell_output_chars = max_shell_output_chars
        self._snapshots: dict[str, SkillSnapshot] = {}
        self._signature = self.loader.signature()

    def get_snapshot(self, agent_id: str, session_id: str | None = None,
                     allowlist: set[str] | None = None) -> SkillSnapshot:
        current_signature = self.loader.signature()
        if current_signature != self._signature:
            self._signature = current_signature
            self.refresh()

        key = f"{agent_id}:{session_id or '__default__'}"
        cached = self._snapshots.get(key)
        if cached is not None:
            return cached

        snapshot = SkillSnapshot(
            key=key,
            created_at=time.time(),
            skills=self.loader.load(allowlist=allowlist),
        )
        self._snapshots[key] = snapshot
        return snapshot

    def refresh(self) -> None:
        self._snapshots.clear()

    def prompt_block(self, snapshot: SkillSnapshot) -> str:
        visible = [skill for skill in snapshot.skills if not skill.hidden]
        if not visible:
            return ""
        lines = [
            "<available_skills>",
            "Skills are loaded progressively. The list below contains only compact metadata.",
            f"Call the `{self.READ_TOOL}` tool before relying on a skill's full instructions.",
            *(skill.prompt_xml() for skill in visible),
            "</available_skills>",
        ]
        return "\n".join(lines)

    def tools_schema(self, snapshot: SkillSnapshot) -> list[dict[str, Any]]:
        skill_names = [skill.name for skill in snapshot.skills]
        if not skill_names:
            return []
        shell_skill_names = [
            skill.name for skill in snapshot.skills
            if self._declared_shell_bins(skill)
        ]
        tools = [
            {
                "type": "function",
                "function": {
                    "name": self.READ_TOOL,
                    "description": "Read the full SKILL.md instructions for one available skill.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "name": {
                                "type": "string",
                                "enum": skill_names,
                                "description": "Skill name from the available_skills list.",
                            }
                        },
                        "required": ["name"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": self.LIST_TOOL,
                    "description": "List available skills and their compact metadata.",
                    "parameters": {
                        "type": "object",
                        "properties": {},
                    },
                },
            },
        ]
        if shell_skill_names:
            tools.append({
                "type": "function",
                "function": {
                    "name": self.SHELL_TOOL,
                    "description": (
                        "Run a command from a skill's instructions. The command is executed "
                        "without shell expansion and is restricted to binaries declared by that skill."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "skill": {
                                "type": "string",
                                "enum": shell_skill_names,
                                "description": "Skill name from the available_skills list.",
                            },
                            "command": {
                                "type": "string",
                                "description": "Command line copied or adapted from the loaded SKILL.md instructions.",
                            },
                            "timeout_seconds": {
                                "type": "integer",
                                "minimum": 1,
                                "maximum": 30,
                                "description": "Optional command timeout. Defaults to 15 seconds.",
                            },
                        },
                        "required": ["skill", "command"],
                    },
                },
            })
        return tools

    async def run_tool(self, snapshot: SkillSnapshot, name: str, arguments: dict[str, Any]) -> str:
        if name == self.READ_TOOL:
            return self.read_skill(snapshot, str(arguments.get("name", "")))
        if name == self.LIST_TOOL:
            return self.list_skills(snapshot)
        if name == self.SHELL_TOOL:
            return await self.run_shell(snapshot, arguments)
        return f"Unknown skill tool: {name}"

    def read_skill(self, snapshot: SkillSnapshot, name: str) -> str:
        skill = snapshot.get(name)
        if not skill:
            available = ", ".join(s.name for s in snapshot.skills)
            return f"Skill {name!r} is not available. Available skills: {available}"
        try:
            text = skill.path.read_text(encoding="utf-8")
        except OSError as e:
            return f"Failed to read skill {name!r}: {e}"

        text = text.replace("{baseDir}", str(skill.base_dir))
        runtime_hint = self._runtime_hint(skill)
        if runtime_hint:
            text = text.rstrip() + "\n\n" + runtime_hint
        if len(text) > self.max_doc_chars:
            text = text[:self.max_doc_chars] + "\n\n[TRUNCATED: skill document exceeded limit]"
        return text

    @staticmethod
    def list_skills(snapshot: SkillSnapshot) -> str:
        payload = [
            {
                "name": skill.name,
                "description": skill.description,
                "location": skill.location,
                "source": skill.source,
            }
            for skill in snapshot.skills
        ]
        return json.dumps(payload, ensure_ascii=False)

    def public_info(self, snapshot: SkillSnapshot) -> list[dict[str, Any]]:
        return [
            {
                "name": skill.name,
                "description": skill.description,
                "location": skill.location,
                "source": skill.source,
                "path": str(skill.path),
                "hidden": skill.hidden,
                "shell_bins": sorted(self._declared_shell_bins(skill)),
            }
            for skill in snapshot.skills
        ]

    async def run_shell(self, snapshot: SkillSnapshot, arguments: dict[str, Any]) -> str:
        skill_name = str(arguments.get("skill", "")).strip()
        command = str(arguments.get("command", "")).strip()
        timeout = self._shell_timeout(arguments.get("timeout_seconds"))

        skill = snapshot.get(skill_name)
        if not skill:
            return f"Skill {skill_name!r} is not available in this session."
        if not command:
            return "Shell command failed: command is required."

        allowed_bins = self._declared_shell_bins(skill)
        if not allowed_bins:
            return (
                f"Shell command denied for skill {skill_name!r}: "
                "the skill does not declare any allowed binaries."
            )
        try:
            argv = shlex.split(command)
        except ValueError as e:
            return f"Shell command failed to parse: {e}"
        if not argv:
            return "Shell command failed: command is empty."

        binary = Path(argv[0]).name
        if binary not in allowed_bins:
            allowed = ", ".join(sorted(allowed_bins))
            return (
                f"Shell command denied for skill {skill_name!r}: "
                f"binary {binary!r} is not allowed. Allowed binaries: {allowed}"
            )

        requested_path = Path(argv[0])
        if requested_path.is_absolute() and requested_path.is_file() and os.access(requested_path, os.X_OK):
            executable = str(requested_path)
        else:
            executable = shutil.which(binary)
        if executable is None:
            return f"Shell command failed: binary {binary!r} was not found on PATH."

        try:
            proc = await asyncio.create_subprocess_exec(
                executable,
                *argv[1:],
                cwd=str(skill.base_dir),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as e:
            return f"Shell command failed to start: {e}"

        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            return f"Shell command timed out after {timeout} seconds."

        stdout_text = stdout.decode("utf-8", errors="replace").strip()
        stderr_text = stderr.decode("utf-8", errors="replace").strip()
        output_parts = []
        if stdout_text:
            output_parts.append(stdout_text)
        if stderr_text:
            output_parts.append(f"[stderr]\n{stderr_text}")
        output = "\n\n".join(output_parts) or "[no output]"
        if len(output) > self.max_shell_output_chars:
            output = output[:self.max_shell_output_chars] + "\n\n[TRUNCATED]"

        return (
            f"Command executed for skill {skill_name!r}: {binary}\n"
            f"Exit code: {proc.returncode}\n"
            f"Output:\n{output}"
        )

    @staticmethod
    def _runtime_hint(skill: SkillDefinition) -> str:
        metadata = skill.metadata or {}
        clawhub = metadata.get("clawhub") if isinstance(metadata.get("clawhub"), dict) else {}
        exec_spec = clawhub.get("exec") if isinstance(clawhub.get("exec"), dict) else {}
        command = str(exec_spec.get("command") or "").strip()
        if not command:
            return ""

        rendered_args = []
        for value in SkillManager._as_list(exec_spec.get("args")):
            rendered = str(value).replace("{{query}}", "\"search query\"")
            rendered_args.append(rendered)
        timeout_ms = exec_spec.get("timeoutMs")
        timeout_seconds = 15
        try:
            timeout_seconds = max(1, min(int(timeout_ms) // 1000, 30))
        except (TypeError, ValueError):
            pass
        command_line = " ".join([command, *rendered_args]).strip()
        payload = {
            "skill": skill.name,
            "command": command_line,
            "timeout_seconds": timeout_seconds,
        }
        return (
            "## QiyeOS runtime\n\n"
            "This ClawHub exec skill can be executed with `run_shell` after reading the skill.\n\n"
            "Example tool arguments:\n"
            "```json\n"
            f"{json.dumps(payload, ensure_ascii=False)}\n"
            "```"
        )

    @staticmethod
    def _declared_shell_bins(skill: SkillDefinition) -> set[str]:
        bins: set[str] = set()
        for meta in SkillManager._metadata_dicts(skill):
            shell = meta.get("shell") if isinstance(meta.get("shell"), dict) else {}
            for value in SkillManager._as_list(shell.get("allowBins") or shell.get("bins")):
                name = Path(str(value)).name.strip()
                if name:
                    bins.add(name)

            requires = meta.get("requires") if isinstance(meta.get("requires"), dict) else {}
            for value in SkillManager._as_list(requires.get("bins")):
                name = Path(str(value)).name.strip()
                if name:
                    bins.add(name)
            for value in SkillManager._as_list(requires.get("oneOfBins")):
                name = Path(str(value)).name.strip()
                if name:
                    bins.add(name)
        return bins

    @staticmethod
    def _metadata_dicts(skill: SkillDefinition) -> list[dict[str, Any]]:
        metadata = skill.metadata or {}
        result: list[dict[str, Any]] = []
        for key in ("qiyeos", "openclaw", "clawdbot"):
            value = metadata.get(key)
            if isinstance(value, dict):
                result.append(value)
        if isinstance(metadata.get("requires"), dict):
            result.append({"requires": metadata["requires"]})
        return result

    @staticmethod
    def _shell_timeout(value: Any) -> int:
        try:
            timeout = int(value)
        except (TypeError, ValueError):
            timeout = 15
        return max(1, min(timeout, 30))

    @staticmethod
    def _as_list(value: Any) -> list[Any]:
        if value is None:
            return []
        if isinstance(value, list):
            return value
        return [value]


def build_default_skill_manager(workspace: Path, extra_dirs: list[Path] | None = None) -> SkillManager:
    return SkillManager(SkillLoader(workspace=workspace, extra_dirs=extra_dirs))
