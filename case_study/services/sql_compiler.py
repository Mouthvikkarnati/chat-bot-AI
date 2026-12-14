"""Database agent compiler: maps a validated QueryPlan to one fixed, allowlisted, parameterized SELECT."""

from ..models import DATED_KINDS, CompiledQuery, QueryPlan, UnsupportedQuery

ORDER_SQL = (
    "SELECT order_id, customer_name, order_date, product_name, status, amount "
    "FROM orders WHERE customer_name = ? COLLATE NOCASE "
    "AND order_date BETWEEN ? AND ? ORDER BY order_date, order_id"
)
ALL_ORDERS_SQL = (
    "SELECT order_id, customer_name, order_date, product_name, status, amount "
    "FROM orders WHERE customer_name = ? COLLATE NOCASE ORDER BY order_date, order_id"
)
RETURNS_SQL = (
    "SELECT r.id AS request_id, json_extract(r.input, '$.order_id') AS order_id, o.order_date, "
    "r.decision, r.reason FROM requests r "
    "JOIN orders o ON o.order_id = json_extract(r.input, '$.order_id') "
    "WHERE r.category = 'return' AND o.customer_name = ? COLLATE NOCASE "
    "AND o.order_date BETWEEN ? AND ? ORDER BY o.order_date, r.created_at"
)
ALL_RETURNS_SQL = (
    "SELECT r.id AS request_id, json_extract(r.input, '$.order_id') AS order_id, o.order_date, "
    "r.decision, r.reason FROM requests r "
    "JOIN orders o ON o.order_id = json_extract(r.input, '$.order_id') "
    "WHERE r.category = 'return' AND o.customer_name = ? COLLATE NOCASE "
    "ORDER BY o.order_date, r.created_at"
)
PRODUCT_SQL = "SELECT name, stock FROM products WHERE name = ? COLLATE NOCASE"
ACCOUNT_SQL = "SELECT name, email FROM customers WHERE name = ? COLLATE NOCASE"
REFUNDS_SQL = (
    "SELECT r.id AS request_id, json_extract(r.input, '$.order_id') AS order_id, "
    "a.status AS ticket_status, r.created_at FROM requests r "
    "JOIN actions a ON a.request_id = r.id WHERE a.kind = 'refund_ticket' "
    "ORDER BY r.created_at DESC LIMIT 20"
)
ALLOWED_SQL = {"orders": ORDER_SQL, "product": PRODUCT_SQL, "account": ACCOUNT_SQL,
               "refunds": REFUNDS_SQL, "returns": RETURNS_SQL}


def compile_plan(plan: QueryPlan) -> CompiledQuery:
    """Return the fixed SQL for the plan kind. Model-supplied text is only ever a bound parameter."""
    sql = ALLOWED_SQL.get(plan.kind)
    if sql is None:
        raise UnsupportedQuery("Query kind is not allowlisted.")
    if plan.kind in DATED_KINDS:
        if plan.start is None and plan.end is None:
            all_history_sql = ALL_ORDERS_SQL if plan.kind == "orders" else ALL_RETURNS_SQL
            return CompiledQuery(all_history_sql, (plan.name,))
        if plan.start is None or plan.end is None:
            raise UnsupportedQuery("A date range must include both a start and end date.")
        return CompiledQuery(sql, (plan.name, plan.start.isoformat(), plan.end.isoformat()))
    if plan.kind == "refunds":
        return CompiledQuery(sql, ())
    return CompiledQuery(sql, (plan.name,))
