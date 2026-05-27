---
name: weather
description: Get current weather and forecasts (no API key required).
homepage: https://wttr.in/:help
metadata: {"clawdbot":{"emoji":"🌤️","requires":{"bins":["curl"]}},"qiyeos":{"requires":{"bins":["curl"]},"shell":{"allowBins":["curl"]}}}
---

# Weather

Two free services, no API keys needed.

## QiyeOS runtime

In QiyeOS, after reading this skill, execute the shell commands below with `run_shell`.

Current weather:
```json
{"skill": "weather", "command": "curl -s \"https://wttr.in/London?format=%l:+%c+%t+%h+%w&m\""}
```

Forecast:
```json
{"skill": "weather", "command": "curl -s \"https://wttr.in/New+York?T&u\""}
```

Command arguments:
- Replace the location path segment with the requested city, place, or airport code. Examples: `London`, `New+York`, `Beijing`, `JFK`.
- Use `?m` or `&m` for metric units; use `?u` or `&u` for US units.

Use the returned weather data directly in the final answer. Do not invent weather values if the lookup fails.

## wttr.in (primary)

Quick one-liner:
```bash
curl -s "https://wttr.in/London?format=3"
# Output: London: ⛅️ +8°C
```

Compact format:
```bash
curl -s "https://wttr.in/London?format=%l:+%c+%t+%h+%w"
# Output: London: ⛅️ +8°C 71% ↙5km/h
```

Full forecast:
```bash
curl -s "https://wttr.in/London?T"
```

Format codes: `%c` condition · `%t` temp · `%h` humidity · `%w` wind · `%l` location · `%m` moon

Tips:
- URL-encode spaces: `wttr.in/New+York`
- Airport codes: `wttr.in/JFK`
- Units: `?m` (metric) `?u` (USCS)
- Today only: `?1` · Current only: `?0`
- PNG: `curl -s "https://wttr.in/Berlin.png" -o /tmp/weather.png`

## Open-Meteo (fallback, JSON)

Free, no key, good for programmatic use:
```bash
curl -s "https://api.open-meteo.com/v1/forecast?latitude=51.5&longitude=-0.12&current_weather=true"
```

Find coordinates for a city, then query. Returns JSON with temp, windspeed, weathercode.

Docs: https://open-meteo.com/en/docs
