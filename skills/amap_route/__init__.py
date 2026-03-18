"""
Amap Route Skill — route planning via 高德地图 API.

Supports driving, transit (bus/metro), and walking directions.
Requires AMAP_API_KEY in .env.
"""

import os
import httpx
from skills.base import BaseSkill


_AMAP_KEY = os.getenv("AMAP_API_KEY", "")


class AmapRouteSkill(BaseSkill):
    name = "amap_route"
    description = "使用高德地图规划路线（驾车/公交/步行），查询两地之间的距离和时间"
    parameters = [
        {"name": "origin", "description": "起点名称或坐标，如：北京天安门", "required": True},
        {"name": "destination", "description": "终点名称或坐标，如：北京西站", "required": True},
        {"name": "mode", "description": "出行方式: driving(驾车), transit(公交), walking(步行)。默认driving", "required": False},
        {"name": "city", "description": "所在城市，公交模式需要。默认北京", "required": False},
    ]

    async def execute(self, origin: str = "", destination: str = "",
                      mode: str = "driving", city: str = "北京", **kwargs) -> str:
        if not _AMAP_KEY:
            return "[错误] 高德地图API密钥未配置。请在 .env 中设置 AMAP_API_KEY。\n获取地址: https://console.amap.com/"

        if not origin or not destination:
            return "[错误] 请提供起点和终点"

        async with httpx.AsyncClient(timeout=15) as client:
            origin_loc = await self._geocode(client, origin, city)
            dest_loc = await self._geocode(client, destination, city)

            if not origin_loc:
                return f"[错误] 无法找到起点: {origin}"
            if not dest_loc:
                return f"[错误] 无法找到终点: {destination}"

            if mode == "transit":
                return await self._transit_route(client, origin_loc, dest_loc, city)
            elif mode == "walking":
                return await self._walking_route(client, origin_loc, dest_loc)
            else:
                return await self._driving_route(client, origin_loc, dest_loc)

    async def _geocode(self, client: httpx.AsyncClient, address: str, city: str) -> str | None:
        if "," in address and all(p.replace(".", "").replace("-", "").isdigit() for p in address.split(",")):
            return address
        resp = await client.get("https://restapi.amap.com/v3/geocode/geo", params={
            "key": _AMAP_KEY, "address": address, "city": city,
        })
        data = resp.json()
        geocodes = data.get("geocodes", [])
        return geocodes[0].get("location", "") if geocodes else None

    async def _driving_route(self, client: httpx.AsyncClient, origin: str, dest: str) -> str:
        resp = await client.get("https://restapi.amap.com/v3/direction/driving", params={
            "key": _AMAP_KEY, "origin": origin, "destination": dest, "strategy": 10,
        })
        data = resp.json()
        paths = data.get("route", {}).get("paths", [])
        if not paths:
            return "未找到驾车路线"

        path = paths[0]
        distance = int(path.get("distance", 0))
        duration = int(path.get("duration", 0))
        tolls = path.get("tolls", "0")

        steps = path.get("steps", [])
        step_lines = []
        for i, step in enumerate(steps[:8], 1):
            instruction = step.get("instruction", "")
            step_dist = int(step.get("distance", 0))
            step_lines.append(f"  {i}. {instruction} ({_fmt_distance(step_dist)})")

        result = (
            f"🚗 驾车路线\n"
            f"📏 总距离: {_fmt_distance(distance)}\n"
            f"⏱️ 预计时间: {_fmt_duration(duration)}\n"
            f"💰 预估路费: ¥{tolls}\n"
        )
        if step_lines:
            result += "\n📋 路线详情:\n" + "\n".join(step_lines)
            if len(steps) > 8:
                result += f"\n  ... 共{len(steps)}步"
        return result

    async def _transit_route(self, client: httpx.AsyncClient, origin: str, dest: str, city: str) -> str:
        resp = await client.get("https://restapi.amap.com/v3/direction/transit/integrated", params={
            "key": _AMAP_KEY, "origin": origin, "destination": dest,
            "city": city, "strategy": 0, "nightflag": 0,
        })
        data = resp.json()
        transits = data.get("route", {}).get("transits", [])
        if not transits:
            return "未找到公交/地铁路线"

        distance = int(data.get("route", {}).get("distance", 0))
        lines = [f"🚌 公交/地铁路线 (共{len(transits)}条方案)\n📏 直线距离: {_fmt_distance(distance)}\n"]

        for idx, transit in enumerate(transits[:3], 1):
            cost = transit.get("cost", "")
            duration = int(transit.get("duration", 0))
            walking_dist = int(transit.get("walking_distance", 0))

            segments_desc = []
            for seg in transit.get("segments", []):
                bus = seg.get("bus", {}).get("buslines", [])
                rail = seg.get("railway", {})
                if bus:
                    bus_name = bus[0].get("name", "公交")
                    via_num = bus[0].get("via_num", 0)
                    segments_desc.append(f"{bus_name}({via_num}站)")
                elif rail and rail.get("name"):
                    segments_desc.append(rail["name"])
                walk = seg.get("walking", {})
                if walk and int(walk.get("distance", 0)) > 200:
                    segments_desc.append(f"步行{_fmt_distance(int(walk['distance']))}")

            route_str = " → ".join(segments_desc) if segments_desc else "步行"
            lines.append(
                f"方案{idx}: {route_str}\n"
                f"  ⏱️ {_fmt_duration(duration)} | 🚶 步行{_fmt_distance(walking_dist)}"
                + (f" | 💰 ¥{cost}" if cost else "")
            )
        return "\n".join(lines)

    async def _walking_route(self, client: httpx.AsyncClient, origin: str, dest: str) -> str:
        resp = await client.get("https://restapi.amap.com/v3/direction/walking", params={
            "key": _AMAP_KEY, "origin": origin, "destination": dest,
        })
        data = resp.json()
        paths = data.get("route", {}).get("paths", [])
        if not paths:
            return "未找到步行路线"

        path = paths[0]
        distance = int(path.get("distance", 0))
        duration = int(path.get("duration", 0))

        steps = path.get("steps", [])
        step_lines = []
        for i, step in enumerate(steps[:6], 1):
            step_lines.append(f"  {i}. {step.get('instruction', '')}")

        result = (
            f"🚶 步行路线\n"
            f"📏 总距离: {_fmt_distance(distance)}\n"
            f"⏱️ 预计时间: {_fmt_duration(duration)}\n"
        )
        if step_lines:
            result += "\n📋 路线:\n" + "\n".join(step_lines)
        return result


def _fmt_distance(meters: int) -> str:
    if meters >= 1000:
        return f"{meters / 1000:.1f}公里"
    return f"{meters}米"


def _fmt_duration(seconds: int) -> str:
    if seconds >= 3600:
        h = seconds // 3600
        m = (seconds % 3600) // 60
        return f"{h}小时{m}分钟"
    return f"{seconds // 60}分钟"
