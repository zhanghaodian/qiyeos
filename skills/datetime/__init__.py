"""
DateTime Skill — provide current date, time, timezone info, and date calculations.

No external API needed — uses Python stdlib.
"""

from datetime import datetime, timedelta, timezone
from skills.base import BaseSkill


_TZ_MAP = {
    "北京": "Asia/Shanghai", "上海": "Asia/Shanghai", "中国": "Asia/Shanghai",
    "东京": "Asia/Tokyo", "日本": "Asia/Tokyo",
    "纽约": "America/New_York", "美东": "America/New_York",
    "洛杉矶": "America/Los_Angeles", "美西": "America/Los_Angeles",
    "伦敦": "Europe/London", "巴黎": "Europe/Paris", "柏林": "Europe/Berlin",
    "悉尼": "Australia/Sydney", "新加坡": "Asia/Singapore",
    "迪拜": "Asia/Dubai", "莫斯科": "Europe/Moscow", "首尔": "Asia/Seoul",
}

_UTC_OFFSETS = {
    "Asia/Shanghai": 8, "Asia/Tokyo": 9,
    "America/New_York": -5, "America/Los_Angeles": -8,
    "Europe/London": 0, "Europe/Paris": 1, "Europe/Berlin": 1,
    "Australia/Sydney": 11, "Asia/Singapore": 8,
    "Asia/Dubai": 4, "Europe/Moscow": 3, "Asia/Seoul": 9,
}

_WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


class DateTimeSkill(BaseSkill):
    name = "datetime"
    description = "获取当前日期时间、计算日期差、查询不同时区的时间"
    parameters = [
        {"name": "action", "description": "操作类型: now(当前时间), convert(时区转换), calc(日期计算)。默认now", "required": False},
        {"name": "timezone", "description": "时区/城市名，如：北京、纽约、东京。默认北京", "required": False},
        {"name": "days", "description": "日期计算的天数偏移，正数为未来，负数为过去", "required": False},
    ]

    async def execute(self, action: str = "now", timezone: str = "北京",
                      days: int = 0, **kwargs) -> str:
        if action == "calc" and days:
            return self._calc_date(int(days), timezone)
        elif action == "convert":
            return self._multi_timezone()
        else:
            return self._current_time(timezone)

    def _current_time(self, tz_name: str) -> str:
        tz_id = _TZ_MAP.get(tz_name, "Asia/Shanghai")
        offset = _UTC_OFFSETS.get(tz_id, 8)
        tz = timezone(timedelta(hours=offset))
        now = datetime.now(tz)

        return (
            f"📅 当前时间 ({tz_name})\n"
            f"日期: {now.strftime('%Y年%m月%d日')} {_WEEKDAYS[now.weekday()]}\n"
            f"时间: {now.strftime('%H:%M:%S')}\n"
            f"时区: UTC{'+' if offset >= 0 else ''}{offset}\n"
            f"Unix时间戳: {int(now.timestamp())}"
        )

    def _multi_timezone(self) -> str:
        lines = ["🌍 全球主要时区时间:\n"]
        for city, tz_id in [
            ("北京", "Asia/Shanghai"), ("东京", "Asia/Tokyo"),
            ("新加坡", "Asia/Singapore"), ("迪拜", "Asia/Dubai"),
            ("莫斯科", "Europe/Moscow"), ("伦敦", "Europe/London"),
            ("巴黎", "Europe/Paris"), ("纽约", "America/New_York"),
            ("洛杉矶", "America/Los_Angeles"), ("悉尼", "Australia/Sydney"),
        ]:
            offset = _UTC_OFFSETS[tz_id]
            tz = timezone(timedelta(hours=offset))
            now = datetime.now(tz)
            lines.append(f"  {city:6s} {now.strftime('%m-%d %H:%M')} (UTC{'+' if offset >= 0 else ''}{offset})")
        return "\n".join(lines)

    def _calc_date(self, days: int, tz_name: str) -> str:
        tz_id = _TZ_MAP.get(tz_name, "Asia/Shanghai")
        offset = _UTC_OFFSETS.get(tz_id, 8)
        tz = timezone(timedelta(hours=offset))
        now = datetime.now(tz)
        target = now + timedelta(days=days)

        direction = "后" if days > 0 else "前"
        abs_days = abs(days)

        return (
            f"📅 日期计算\n"
            f"今天: {now.strftime('%Y年%m月%d日')} {_WEEKDAYS[now.weekday()]}\n"
            f"{abs_days}天{direction}: {target.strftime('%Y年%m月%d日')} {_WEEKDAYS[target.weekday()]}\n"
        )
