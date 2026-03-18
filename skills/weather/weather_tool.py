"""
Weather Skill — fetch real-time weather data from Open-Meteo (free, no API key).

Supports:
- Current weather (temperature, humidity, wind, weather condition)
- 3-day forecast
- Global city search via geocoding
"""

import httpx
from skills.base import BaseSkill

# Chinese city name → English mapping for better geocoding hit rate
_CITY_ALIAS = {
    "北京": "Beijing", "上海": "Shanghai", "广州": "Guangzhou",
    "深圳": "Shenzhen", "杭州": "Hangzhou", "成都": "Chengdu",
    "重庆": "Chongqing", "武汉": "Wuhan", "南京": "Nanjing",
    "西安": "Xi'an", "天津": "Tianjin", "苏州": "Suzhou",
    "长沙": "Changsha", "郑州": "Zhengzhou", "青岛": "Qingdao",
    "大连": "Dalian", "厦门": "Xiamen", "昆明": "Kunming",
    "合肥": "Hefei", "福州": "Fuzhou", "济南": "Jinan",
    "哈尔滨": "Harbin", "沈阳": "Shenyang", "长春": "Changchun",
    "南宁": "Nanning", "贵阳": "Guiyang", "太原": "Taiyuan",
    "石家庄": "Shijiazhuang", "兰州": "Lanzhou", "海口": "Haikou",
    "银川": "Yinchuan", "西宁": "Xining", "拉萨": "Lhasa",
    "乌鲁木齐": "Urumqi", "呼和浩特": "Hohhot", "香港": "Hong Kong",
    "澳门": "Macau", "台北": "Taipei", "东京": "Tokyo",
    "首尔": "Seoul", "纽约": "New York", "伦敦": "London",
    "巴黎": "Paris", "洛杉矶": "Los Angeles", "旧金山": "San Francisco",
}

# WMO weather code → Chinese description
_WEATHER_CODES = {
    0: "晴朗", 1: "大部晴朗", 2: "多云", 3: "阴天",
    45: "雾", 48: "雾凇",
    51: "小毛毛雨", 53: "毛毛雨", 55: "密集毛毛雨",
    56: "冻毛毛雨", 57: "密集冻毛毛雨",
    61: "小雨", 63: "中雨", 65: "大雨",
    66: "小冻雨", 67: "大冻雨",
    71: "小雪", 73: "中雪", 75: "大雪",
    77: "雪粒",
    80: "小阵雨", 81: "中阵雨", 82: "暴雨",
    85: "小阵雪", 86: "大阵雪",
    95: "雷阵雨", 96: "雷阵雨伴小冰雹", 99: "雷阵雨伴大冰雹",
}


class WeatherSkill(BaseSkill):
    name = "weather"
    description = "查询全球城市的实时天气和未来3天预报，支持中文城市名"
    parameters = [
        {"name": "city", "description": "城市名称，如：北京、Shanghai、东京", "required": True},
    ]

    async def execute(self, city: str = "", **kwargs) -> str:
        if not city:
            return "[错误] 请提供城市名称"

        # Resolve Chinese city names
        resolved = _CITY_ALIAS.get(city.strip(), city.strip())

        # Step 1: Geocoding
        geo = await self._geocoding(resolved)
        if not geo:
            # Retry with original input if alias lookup changed it
            if resolved != city.strip():
                geo = await self._geocoding(city.strip())
            if not geo:
                return f"未找到城市「{city}」，请尝试使用英文名称（如 Beijing、Tokyo）。"

        lat, lon, name, country = geo

        # Step 2: Fetch weather
        weather = await self._fetch_weather(lat, lon)
        if not weather:
            return f"获取「{name}」的天气数据失败，请稍后重试。"

        # Step 3: Format output
        return self._format_output(name, country, weather)

    async def _geocoding(self, city_name: str) -> tuple | None:
        """Convert city name to coordinates via Open-Meteo geocoding API."""
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(
                    "https://geocoding-api.open-meteo.com/v1/search",
                    params={"name": city_name, "count": 1, "format": "json"},
                )
                if resp.status_code != 200:
                    return None
                data = resp.json()

            results = data.get("results")
            if not results:
                return None

            r = results[0]
            return r["latitude"], r["longitude"], r["name"], r.get("country", "")
        except Exception:
            return None

    async def _fetch_weather(self, lat: float, lon: float) -> dict | None:
        """Fetch current weather + 3-day forecast from Open-Meteo."""
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(
                    "https://api.open-meteo.com/v1/forecast",
                    params={
                        "latitude": lat,
                        "longitude": lon,
                        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m,wind_direction_10m",
                        "daily": "weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset",
                        "timezone": "auto",
                        "forecast_days": 3,
                    },
                )
                if resp.status_code != 200:
                    return None
                return resp.json()
        except Exception:
            return None

    def _format_output(self, city: str, country: str, data: dict) -> str:
        """Format weather data into readable text for LLM consumption."""
        current = data.get("current", {})
        daily = data.get("daily", {})

        weather_desc = _WEATHER_CODES.get(current.get("weather_code", -1), "未知")
        temp = current.get("temperature_2m", "N/A")
        feels_like = current.get("apparent_temperature", "N/A")
        humidity = current.get("relative_humidity_2m", "N/A")
        wind_speed = current.get("wind_speed_10m", "N/A")
        wind_dir = current.get("wind_direction_10m", "")

        lines = [
            f"📍 {city}, {country}" if country else f"📍 {city}",
            f"",
            f"🌤️ 当前天气: {weather_desc}",
            f"🌡️ 温度: {temp}°C（体感 {feels_like}°C）",
            f"💧 湿度: {humidity}%",
            f"💨 风速: {wind_speed} km/h" + (f"，风向 {wind_dir}°" if wind_dir else ""),
            f"",
            f"📅 未来预报:",
        ]

        times = daily.get("time", [])
        highs = daily.get("temperature_2m_max", [])
        lows = daily.get("temperature_2m_min", [])
        codes = daily.get("weather_code", [])
        sunrises = daily.get("sunrise", [])
        sunsets = daily.get("sunset", [])

        for i in range(min(3, len(times))):
            desc = _WEATHER_CODES.get(codes[i] if i < len(codes) else -1, "未知")
            high = highs[i] if i < len(highs) else "N/A"
            low = lows[i] if i < len(lows) else "N/A"
            line = f"  📆 {times[i]}: {desc}，{high}°C / {low}°C"
            if i < len(sunrises) and i < len(sunsets):
                sunrise = sunrises[i].split("T")[-1] if "T" in sunrises[i] else sunrises[i]
                sunset = sunsets[i].split("T")[-1] if "T" in sunsets[i] else sunsets[i]
                line += f"  (日出 {sunrise} / 日落 {sunset})"
            lines.append(line)

        lines.append("")
        lines.append("数据来源: Open-Meteo (open-meteo.com)")
        return "\n".join(lines)
