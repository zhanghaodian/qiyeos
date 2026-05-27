"""
OpenClaw-style skill discovery for QiyeOS.

A skill is a folder containing SKILL.md. Only frontmatter metadata is loaded
into the prompt; the full markdown is read lazily through a tool call.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SkillDefinition:
    name: str
    description: str
    path: Path
    base_dir: Path
    source: str
    location: str
    metadata: dict[str, Any] = field(default_factory=dict)
    hidden: bool = False

    def prompt_xml(self) -> str:
        return (
            "<skill>"
            f"<name>{escape(self.name)}</name>"
            f"<description>{escape(self.description)}</description>"
            f"<location>{escape(self.location)}</location>"
            "</skill>"
        )


@dataclass(frozen=True)
class SkillRoot:
    path: Path
    source: str
    precedence: int


def _parse_scalar(value: str) -> Any:
    value = value.strip()
    if not value:
        return ""
    if value in {"true", "True"}:
        return True
    if value in {"false", "False"}:
        return False
    if value in {"null", "None"}:
        return None
    if (value.startswith("{") and value.endswith("}")) or (
        value.startswith("[") and value.endswith("]")
    ):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    if (value.startswith('"') and value.endswith('"')) or (
        value.startswith("'") and value.endswith("'")
    ):
        return value[1:-1]
    return value


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Parse simple AgentSkills-style YAML frontmatter."""
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end == -1:
        return {}, text

    meta: dict[str, Any] = {}
    for raw_line in text[3:end].splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, _, value = line.partition(":")
        meta[key.strip()] = _parse_scalar(value)
    return meta, text[end + 4:].lstrip("\n")


def parse_clawhub_skill_yaml(text: str) -> dict[str, Any]:
    """Parse the small ClawHub skill.yaml shape without adding a YAML dependency."""
    data: dict[str, Any] = {}
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        raw = lines[i]
        if not raw.strip() or raw.lstrip().startswith("#") or raw.startswith((" ", "\t")):
            i += 1
            continue

        if raw.startswith("description:"):
            _, _, value = raw.partition(":")
            value = value.strip()
            if value in {">", "|"}:
                block: list[str] = []
                i += 1
                while i < len(lines):
                    child = lines[i]
                    if child and not child.startswith((" ", "\t")):
                        i -= 1
                        break
                    if child.strip():
                        block.append(child.strip())
                    i += 1
                data["description"] = " ".join(block).strip()
            else:
                data["description"] = _parse_scalar(value)
        elif raw.startswith("exec:"):
            exec_data: dict[str, Any] = {}
            i += 1
            while i < len(lines):
                child = lines[i]
                if child and not child.startswith((" ", "\t")):
                    i -= 1
                    break
                stripped = child.strip()
                if stripped.startswith("command:"):
                    _, _, value = stripped.partition(":")
                    exec_data["command"] = _parse_scalar(value)
                elif stripped.startswith("timeoutMs:"):
                    _, _, value = stripped.partition(":")
                    try:
                        exec_data["timeoutMs"] = int(value.strip())
                    except ValueError:
                        exec_data["timeoutMs"] = value.strip()
                elif stripped.startswith("args:"):
                    args: list[Any] = []
                    i += 1
                    while i < len(lines):
                        arg_line = lines[i].strip()
                        if not arg_line:
                            i += 1
                            continue
                        if not lines[i].startswith((" ", "\t")) or not arg_line.startswith("-"):
                            i -= 1
                            break
                        _, _, value = arg_line.partition("-")
                        args.append(_parse_scalar(value.strip()))
                        i += 1
                    exec_data["args"] = args
                i += 1
            data["exec"] = exec_data
        elif ":" in raw:
            key, _, value = raw.partition(":")
            data[key.strip()] = _parse_scalar(value)
        i += 1
    return data


class SkillLoader:
    """Discovers eligible skills from OpenClaw-like roots and precedence."""

    def __init__(self, workspace: Path, extra_dirs: list[Path] | None = None):
        self.workspace = workspace.resolve()
        self.extra_dirs = [p.expanduser().resolve() for p in (extra_dirs or []) if str(p).strip()]

    def roots(self) -> list[SkillRoot]:
        home = Path.home()
        roots: list[SkillRoot] = []
        for extra in self.extra_dirs:
            roots.append(SkillRoot(extra, "extra", 10))
        roots.extend([
            SkillRoot(self.workspace / "bundled_skills", "bundled", 20),
            SkillRoot(home / ".qiyeos" / "skills", "managed", 30),
            SkillRoot(home / ".agents" / "skills", "personal-agent", 40),
            SkillRoot(self.workspace / ".agents" / "skills", "project-agent", 50),
            SkillRoot(self.workspace / "skills", "workspace", 60),
        ])
        return roots

    def load(self, allowlist: set[str] | None = None) -> list[SkillDefinition]:
        by_name: dict[str, SkillDefinition] = {}
        by_precedence: dict[str, int] = {}

        for root in self.roots():
            if not root.path.exists():
                continue
            for skill_path in self._iter_skill_files(root.path):
                skill = self._read_skill(skill_path, root)
                if not skill or not self._is_eligible(skill):
                    continue
                if allowlist is not None and skill.name not in allowlist:
                    continue
                previous = by_precedence.get(skill.name, -1)
                if root.precedence >= previous:
                    by_name[skill.name] = skill
                    by_precedence[skill.name] = root.precedence

        return sorted(by_name.values(), key=lambda s: s.name)

    def signature(self) -> tuple[tuple[str, int, int], ...]:
        entries: list[tuple[str, int, int]] = []
        for root in self.roots():
            if not root.path.exists():
                continue
            for skill_path in self._iter_skill_files(root.path):
                for path in (skill_path, skill_path.parent / "skill.yaml"):
                    try:
                        stat = path.stat()
                    except OSError:
                        continue
                    entries.append((str(path), stat.st_mtime_ns, stat.st_size))
        return tuple(sorted(entries))

    def _iter_skill_files(self, root: Path) -> list[Path]:
        resolved_root = root.resolve()
        candidates: list[Path] = []
        for pattern in ("*/SKILL.md", "*/*/SKILL.md", "*/skill.md", "*/*/skill.md"):
            for path in resolved_root.glob(pattern):
                resolved = path.resolve()
                if resolved.is_file() and self._inside(resolved, resolved_root):
                    candidates.append(resolved)
        return sorted(set(candidates))

    @staticmethod
    def _inside(path: Path, root: Path) -> bool:
        try:
            path.relative_to(root)
            return True
        except ValueError:
            return False

    def _read_skill(self, path: Path, root: SkillRoot) -> SkillDefinition | None:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return None

        meta, _ = parse_frontmatter(text)
        clawhub_meta = self._read_clawhub_metadata(path.parent)
        name = str(meta.get("name") or path.parent.name).strip()
        description = str(meta.get("description") or clawhub_meta.get("description") or "").strip()
        if not name or not description:
            return None

        metadata = meta.get("metadata") if isinstance(meta.get("metadata"), dict) else {}
        if clawhub_meta:
            metadata = dict(metadata)
            metadata["clawhub"] = clawhub_meta
            command = str((clawhub_meta.get("exec") or {}).get("command") or "").strip()
            if command:
                binary = Path(command).name
                metadata.setdefault("requires", {}).setdefault("bins", [binary])
                metadata.setdefault("qiyeos", {}).setdefault("shell", {}).setdefault("allowBins", [binary])
        hidden = bool(meta.get("hidden") or meta.get("prompt-hidden"))
        try:
            location = str(path.parent.resolve().relative_to(self.workspace))
        except ValueError:
            location = str(path.parent)

        return SkillDefinition(
            name=name,
            description=description,
            path=path,
            base_dir=path.parent,
            source=root.source,
            location=location,
            metadata=metadata,
            hidden=hidden,
        )

    @staticmethod
    def _read_clawhub_metadata(base_dir: Path) -> dict[str, Any]:
        path = base_dir / "skill.yaml"
        if not path.exists():
            return {}
        try:
            return parse_clawhub_skill_yaml(path.read_text(encoding="utf-8"))
        except OSError:
            return {}

    def _is_eligible(self, skill: SkillDefinition) -> bool:
        qiyeos_meta = self._qiyeos_metadata(skill)
        if qiyeos_meta.get("alwaysInclude") is True:
            return True

        os_filter = qiyeos_meta.get("os") or qiyeos_meta.get("platforms")
        if os_filter:
            allowed = {str(v).lower() for v in self._as_list(os_filter)}
            current = platform.system().lower()
            aliases = {
                "darwin": "darwin",
                "macos": "darwin",
                "linux": "linux",
                "windows": "windows",
                "win32": "windows",
            }
            normalized = {aliases.get(v, v) for v in allowed}
            if aliases.get(current, current) not in normalized:
                return False

        requires = qiyeos_meta.get("requires") if isinstance(qiyeos_meta.get("requires"), dict) else {}
        for binary in self._as_list(requires.get("bins")):
            if shutil.which(str(binary)) is None:
                return False
        one_of_bins = self._as_list(requires.get("oneOfBins"))
        if one_of_bins and not any(shutil.which(str(binary)) for binary in one_of_bins):
            return False
        for env_name in self._as_list(requires.get("env")):
            if not os.getenv(str(env_name)):
                return False
        return True

    @staticmethod
    def _qiyeos_metadata(skill: SkillDefinition) -> dict[str, Any]:
        metadata = skill.metadata or {}
        qiyeos_meta = metadata.get("qiyeos")
        if isinstance(qiyeos_meta, dict):
            return qiyeos_meta
        openclaw_meta = metadata.get("openclaw")
        if isinstance(openclaw_meta, dict):
            return openclaw_meta
        return {}

    @staticmethod
    def _as_list(value: Any) -> list[Any]:
        if value is None:
            return []
        if isinstance(value, list):
            return value
        return [value]
