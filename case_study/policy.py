"""Pure, fictional 30-day sample return policy. Python makes every decision; the LLM never does."""

from dataclasses import dataclass
from datetime import date

RETURN_WINDOW_DAYS = 30
APPROVABLE_REASON = "changed mind"


@dataclass(frozen=True)
class Decision:
    decision: str
    reason: str


def evaluate(order_date: date, today: date, reason: str, status: str = "delivered") -> Decision:
    """Approve, deny, or escalate. Ambiguous cases are escalated to human review."""
    age = (today - order_date).days
    if status.lower() != "delivered":
        return Decision("escalate", "Order is not marked delivered.")
    if age < 0:
        return Decision("escalate", "Order date is in the future.")
    if reason.strip().lower() != APPROVABLE_REASON:
        return Decision("escalate", "Reason requires human review.")
    if age > RETURN_WINDOW_DAYS:
        return Decision("deny", f"Order is outside the {RETURN_WINDOW_DAYS}-day return window.")
    return Decision("approve", f"Order is within the {RETURN_WINDOW_DAYS}-day return window.")
