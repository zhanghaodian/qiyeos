"""
SkillRegistry — manages available skills and provides prompt injection + execution.

The registry:
1. Holds all registered skills
2. Generates a prompt block describing available skills for LLM
3. Parses LLM output to detect skill calls
4. Executes skills and returns results
"""

import json
import re

from .base import BaseSkill


# Format the LLM must use to invoke a skill
SKILL_CALL_PATTERN = re.compile(
    r"\[SKILL_CALL\]\s*```json\s*(\{.*?\})\s*```",
    re.DOTALL,
)

# Alternative simpler pattern
SKILL_CALL_SIMPLE = re.compile(
    r"\[SKILL_CALL\]\s*(\{.*?\})",
    re.DOTALL,
)


class SkillRegistry:
    """Central registry for all agent skills."""

    def __init__(self):
        self._skills: dict[str, BaseSkill] = {}

    def register(self, skill: BaseSkill) -> None:
        self._skills[skill.name] = skill

    def get(self, name: str) -> BaseSkill | None:
        return self._skills.get(name)

    def list_skills(self) -> list[BaseSkill]:
        return list(self._skills.values())

    def get_prompt_block(self) -> str:
        """Generate a prompt block describing all available skills for LLM."""
        if not self._skills:
            return ""

        lines = [
            "=== 可用技能 (Skills) ===",
            "你可以调用以下技能来获取实时信息。需要调用时，请在回复中使用以下格式:",
            "",
            "[SKILL_CALL]",
            '```json',
            '{"skill": "技能名称", "params": {"参数名": "参数值"}}',
            '```',
            "",
            "【最重要的规则 — 必须调用技能的场景】:",
            "当任务/问题涉及以下内容时，你必须先调用技能获取数据，绝对不能自己回答:",
            "  → 新闻、热点、最新动态、最新进展、今日/最近发生了什么 → 调用 web_search（设置 topic 为 news）",
            "  → 天气 → 调用 weather",
            "  → 任何需要实时、最新信息的问题 → 调用 web_search",
            "如果你不确定自己的知识是否过时，也应该调用 web_search 确认。",
            "违反此规则（自己编造而不调技能）是最严重的错误。",
            "",
            "技能调用格式规则:",
            "- 每次回复中最多调用一个技能",
            "- 调用技能时，回复中只包含 [SKILL_CALL] 块，不要添加其他内容",
            "- 收到技能结果后，基于结果为用户组织回答，不要添加技能未提供的内容",
            "- 【严禁编造】如果技能调用失败，如实告知用户，绝不编造",
            "",
            "可用技能列表:",
        ]
        for skill in self._skills.values():
            params_desc = ", ".join(
                f"{p['name']}({'必填' if p.get('required') else '可选'}: {p['description']})"
                for p in skill.parameters
            )
            lines.append(f"  - {skill.name}: {skill.description}")
            if params_desc:
                lines.append(f"    参数: {params_desc}")

        lines.append("=== 技能列表结束 ===")
        return "\n".join(lines)

    def parse_skill_call(self, text: str) -> dict | None:
        """Parse LLM output for a skill call. Returns {skill, params} or None."""
        # Try fenced JSON first
        m = SKILL_CALL_PATTERN.search(text)
        if not m:
            m = SKILL_CALL_SIMPLE.search(text)
        if not m:
            return None

        try:
            data = json.loads(m.group(1))
            skill_name = data.get("skill")
            params = data.get("params", {})
            if skill_name and skill_name in self._skills:
                return {"skill": skill_name, "params": params}
        except (json.JSONDecodeError, AttributeError):
            pass
        return None

    async def execute(self, skill_name: str, params: dict) -> str:
        """Execute a skill by name with given params."""
        skill = self._skills.get(skill_name)
        if not skill:
            return f"[错误] 技能 '{skill_name}' 不存在"
        try:
            result = await skill.execute(**params)
            return result
        except Exception as e:
            return f"[错误] 技能 '{skill_name}' 执行失败: {e}"

    def get_skills_info(self) -> list[dict]:
        """Return skill metadata for API responses."""
        return [s.get_schema() for s in self._skills.values()]
