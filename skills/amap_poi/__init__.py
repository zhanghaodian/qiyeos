"""
Amap POI Skill — search points of interest via 高德地图 API.

Requires AMAP_API_KEY in .env.
"""

import os
import httpx
from skills.base import BaseSkill


_AMAP_KEY = os.getenv("AMAP_API_KEY", "")


class AmapPOISkill(BaseSkill):
    name = "amap_poi"
    description = "搜索附近的地点/兴趣点(POI)，如餐厅、加油站、医院等"
    parameters = [
        {"name": "keywords", "description": "搜索关键词，如：火锅、加油站、三甲医院", "required": True},
        {"name": "city", "description": "所在城市，默认北京", "required": False},
        {"name": "count", "description": "返回数量，默认5", "required": False},
    ]

    async def execute(self, keywords: str = "", city: str = "北京",
                      count: int = 5, **kwargs) -> str:
        if not _AMAP_KEY:
            return "[错误] 高德地图API密钥未配置。请在 .env 中设置 AMAP_API_KEY。"

        if not keywords:
            return "[错误] 请提供搜索关键词"

        count = min(int(count), 10)
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get("https://restapi.amap.com/v3/place/text", params={
                "key": _AMAP_KEY, "keywords": keywords, "city": city,
                "offset": count, "page": 1, "extensions": "all",
            })
            data = resp.json()

        pois = data.get("pois", [])
        if not pois:
            return f"在{city}未找到与「{keywords}」相关的地点"

        lines = [f"📍 在{city}搜索「{keywords}」找到 {data.get('count', len(pois))} 个结果:\n"]
        for i, poi in enumerate(pois[:count], 1):
            name = poi.get("name", "")
            address = poi.get("address", "")
            tel = poi.get("tel", "")
            ptype = poi.get("type", "").split(";")[0] if poi.get("type") else ""
            rating = poi.get("biz_ext", {}).get("rating", "")

            line = f"{i}. {name}"
            if ptype:
                line += f" [{ptype}]"
            if rating:
                line += f" ⭐{rating}"
            lines.append(line)
            if address:
                lines.append(f"   📫 {address}")
            if tel:
                lines.append(f"   📞 {tel}")

        return "\n".join(lines)
