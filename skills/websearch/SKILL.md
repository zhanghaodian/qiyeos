# WebSearch (SearXNG)

Search the web using a local SearXNG instance.

## What this skill does
This skill performs a web search by executing a local `websearch` command,
which queries a self-hosted SearXNG instance and returns search results.

It is designed to give OpenClaw access to up-to-date information without
using paid search APIs.

## Inputs
- **query** (string, required)  
  The search query to look up on the web.

## Outputs
- **results** (string)  
  Raw results returned by SearXNG (JSON or text, depending on configuration).

## Requirements
- `/usr/local/bin/websearch` must exist and be executable.
- A running SearXNG instance accessible from the host.

## Security
This skill runs inside OpenClaw’s sandboxed exec environment.
No network access is granted beyond what the host allows.

## Example
Search for recent Linux kernel releases:

```bash
/usr/local/bin/websearch "Linux kernel latest release"
```

For current events, breaking news, or "latest/today" questions, prefer news-oriented
queries. The local wrapper automatically switches to news engines when the query
contains words such as `news`, `latest`, `today`, `新闻`, `最新`, or `今天`.

```bash
/usr/local/bin/websearch "AI latest news OpenAI Google DeepMind Anthropic May 2026"
```

You can force news mode when needed:

```bash
/usr/local/bin/websearch --news "AI latest news OpenAI Google DeepMind Anthropic"
```

When the user asks in Chinese about global technology news, translate the search
keywords to concise English terms before searching, then answer the user in Chinese.

When answering time-sensitive questions, distinguish exact same-day results from
recent results. Do not call an item "today's news" unless the returned title,
content, or published date supports that date; otherwise say "recent results"
and include the visible dates when available.
