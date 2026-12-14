"""Formatting agent: factual one-line summaries of query results. It never calls the model."""

from ..models import QueryPlan


def _period(plan: QueryPlan) -> str:
    if plan.start is None and plan.end is None:
        return "across all available history"
    if plan.start is None or plan.end is None:
        raise ValueError("A query period must include both a start and end date.")
    return f"between {plan.start.isoformat()} and {plan.end.isoformat()}"


def summarize(plan: QueryPlan, rows: list[dict]) -> str:
    if plan.kind == "refunds":
        return f"{len(rows)} recent refund ticket(s)."
    if plan.kind == "returns":
        return f"{len(rows)} return request(s) for {plan.name} {_period(plan)}."
    if plan.kind == "orders":
        return f"{len(rows)} order(s) for {plan.name} {_period(plan)}."
    if plan.kind == "product":
        if not rows:
            return f"No product named {plan.name} was found."
        return f"{rows[0]['name']} has {rows[0]['stock']} unit(s) in stock."
    if not rows:
        return f"No customer account named {plan.name} was found."
    return f"Account for {rows[0]['name']} is on file."
