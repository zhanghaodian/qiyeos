---
name: datetime
description: Answer questions about the current date, weekday, and simple date calculations using the current time injected by QiyeOS.
metadata: {"qiyeos":{"alwaysInclude":true}}
---

# DateTime

Use this skill when the user asks about:

- Current date or weekday.
- Current local time shown in the system prompt.
- Simple relative dates such as tomorrow, next week, 30 days later, or 7 days ago.

QiyeOS injects the current time into every agent system prompt. Use that injected value as the source of truth.

If the user asks for precise timezone conversion and the needed timezone information is not present, say that QiyeOS currently only has the injected local time available.
