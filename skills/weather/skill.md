---
name: weather
description: 查询全球城市的实时天气和未来3天预报，支持中文城市名。基于Open-Meteo免费API，无需API Key。
---

# Weather 技能

## 功能概述
通过 Open-Meteo API 获取实时气象数据，免费、无需 API Key。

## 核心能力
- 实时天气查询（温度、体感温度、湿度、风力风向、天气状况）
- 未来3天预报（最高/最低温度、日出日落）
- 支持中文城市名（内置常用中文→英文映射）
- 全球城市搜索（通过 geocoding API）

## 参数
- `city`（必填）: 城市名称，支持中文或英文，如：北京、Shanghai、东京

## 依赖
- httpx（异步 HTTP 客户端）
