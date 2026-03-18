"""
Data loader — reads mock data files and provides formatted context for agents.
"""

import json
from pathlib import Path

DATA_DIR = Path(__file__).parent


def _load(filename: str):
    path = DATA_DIR / filename
    if not path.exists():
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_customer_tickets() -> list[dict] | None:
    return _load("customer_tickets.json")


def load_refund_records() -> list[dict] | None:
    return _load("refund_records.json")


def load_sales_orders() -> dict | None:
    return _load("sales_orders.json")


def load_sentiment_posts() -> list[dict] | None:
    return _load("sentiment_posts.json")


def load_business_metrics() -> dict | None:
    return _load("business_metrics.json")


def format_for_prompt(data, max_chars: int = 6000) -> str:
    """Convert data to a compact JSON string, truncated if too long."""
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n... (数据已截断)"
    return text


# ── Relevance check — only inject domain data when query matches ──

_DOMAIN_KEYWORDS = {
    "customer_service": [
        "客服", "工单", "投诉", "退款", "退货", "配送", "物流", "客户",
        "售后", "申诉", "差评", "满意度", "response", "ticket", "refund",
        "催", "延迟", "到账", "处理", "回复", "服务",
    ],
    "sales": [
        "销售", "订单", "营收", "GMV", "转化率", "客单价", "支付",
        "退款", "退货", "品类", "销量", "revenue", "order", "成交",
        "促销", "618", "双11", "大促", "业绩",
    ],
    "sentiment": [
        "舆情", "口碑", "微博", "小红书", "抖音", "知乎", "黑猫",
        "帖子", "评论", "情绪", "负面", "正面", "KOL", "热搜",
        "品牌", "声量", "传播", "社交", "sentiment", "公关",
    ],
    "analyst": [
        "分析", "报告", "指标", "数据", "趋势", "同比", "环比",
        "经营", "效能", "成本", "利润", "ROI", "KPI", "SLA",
        "退款", "工单", "客服", "销售", "pipeline", "断点",
        "风险", "预警", "仪表盘", "dashboard", "业务",
    ],
}


def is_domain_relevant(query: str, domain: str) -> bool:
    """Check if user query is related to a specific business domain."""
    keywords = _DOMAIN_KEYWORDS.get(domain, [])
    query_lower = query.lower()
    return any(kw in query_lower for kw in keywords)


def get_customer_service_context() -> str:
    """Get formatted data context for customer service agent."""
    tickets = load_customer_tickets()
    refunds = load_refund_records()
    if not tickets and not refunds:
        return ""
    parts = []
    if tickets:
        parts.append(f"=== 客服工单数据（共{len(tickets)}条） ===\n{format_for_prompt(tickets)}")
    if refunds:
        parts.append(f"=== 退款记录数据（共{len(refunds)}条） ===\n{format_for_prompt(refunds)}")
    return "\n\n".join(parts)


def get_sales_context() -> str:
    """Get formatted data context for sales agent."""
    sales = load_sales_orders()
    refunds = load_refund_records()
    if not sales and not refunds:
        return ""
    parts = []
    if sales:
        parts.append(f"=== 销售与订单数据 ===\n{format_for_prompt(sales)}")
    if refunds:
        parts.append(f"=== 退款流程数据（共{len(refunds)}条） ===\n{format_for_prompt(refunds, max_chars=3000)}")
    return "\n\n".join(parts)


def get_sentiment_context() -> str:
    """Get formatted data context for sentiment agent."""
    posts = load_sentiment_posts()
    if not posts:
        return ""
    return f"=== 舆情监控数据（共{len(posts)}条） ===\n{format_for_prompt(posts)}"


def get_analyst_context() -> str:
    """Get formatted data context for analyst agent."""
    metrics = load_business_metrics()
    sales = load_sales_orders()
    refunds = load_refund_records()
    if not metrics and not sales:
        return ""
    parts = []
    if metrics:
        parts.append(f"=== 业务指标数据 ===\n{format_for_prompt(metrics)}")
    if sales:
        parts.append(f"=== 销售概览 ===\n{format_for_prompt(sales.get('summary', {}))}\n{format_for_prompt(sales.get('refund_pipeline_stats', {}))}")
    if refunds:
        parts.append(f"=== 退款明细（共{len(refunds)}条） ===\n{format_for_prompt(refunds, max_chars=3000)}")
    return "\n\n".join(parts)
