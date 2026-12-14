"""Streamlit interface for the return-triage and support-retrieval workflows (fictional data only)."""

import logging
import sqlite3
from datetime import date

import streamlit as st
from pydantic import ValidationError

from typing import NamedTuple

from case_study.ai.client import AzureOpenAIChatClient, CopilotChatClient
from case_study.ai.extraction import ReturnExtractor
from case_study.ai.planning import ModelQueryPlanner
from case_study.config import load_settings
from case_study.database import Database
from case_study.monitoring import Monitor, average_processing_ms
from case_study.repository import Repository
from case_study.services.retrieval import RetrievalService
from case_study.services.triage import TriageService

logger = logging.getLogger("case_study.ui")
REASONS = ["Changed mind", "Damaged", "Defective", "Wrong item", "Other"]


class Services(NamedTuple):
    repository: Repository
    triage: TriageService
    retrieval: RetrievalService | None


@st.cache_resource
def get_settings():
    settings = load_settings()
    logging.basicConfig(level=settings.log_level,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    return settings


def build_services(connection, settings) -> Services:
    """Create the repository and configured AI services."""
    repo = Repository(connection)
    monitor = Monitor(repo)
    client = None
    if settings.ai_enabled and settings.ai_provider == "copilot":
        client = CopilotChatClient()
    elif settings.azure:
        client = AzureOpenAIChatClient(settings.azure)
    extractor = ReturnExtractor(client) if client else None
    retrieval = RetrievalService(repo, monitor, ModelQueryPlanner(client)) if client else None
    return Services(
        repository=repo,
        triage=TriageService(repo, monitor, date.today, extractor),
        retrieval=retrieval,
    )


def open_services(settings):
    db = Database(settings.db_path)
    db.initialize()
    return db, build_services(db.connection, settings)


def render_triage(services):
    st.subheader("Return & refund triage")
    st.write("Sample policy (fictional): delivered orders with a 'changed mind' reason are approved within "
             "30 days of the order date; ambiguous cases go to human review. Python makes every decision.")
    mode = st.radio("Input style", ["Structured form", "Natural language"], horizontal=True, key="triage_mode")
    if mode == "Structured form":
        with st.form("triage_structured"):
            order_id = st.text_input("Order ID", placeholder="ORD-1001", key="t_order")
            customer = st.text_input("Customer name", placeholder="John Doe", key="t_customer")
            reason = st.selectbox("Reason", REASONS, key="t_reason")
            request_type = st.selectbox("Request type", ["return", "refund"], key="t_type")
            submitted = st.form_submit_button("Evaluate request", type="primary")
        if submitted:
            try:
                result = services.triage.submit(order_id, customer, reason, request_type)
                show_triage_result(result)
            except ValidationError:
                st.error("Check the order ID, customer name, and reason, then try again.")
            except sqlite3.Error:
                logger.exception("Structured triage failed")
                st.error("The request could not be saved. Check the application logs and try again.")
    else:
        with st.form("triage_text"):
            text = st.text_area("Describe the request", placeholder="I want to return order ORD-1001, I changed my mind.",
                                key="t_text", max_chars=1000)
            customer = st.text_input("Customer name", placeholder="John Doe", key="t_text_customer")
            request_type = st.selectbox("Request type", ["return", "refund"], key="t_text_type")
            submitted = st.form_submit_button("Evaluate request", type="primary")
        if submitted:
            try:
                result = services.triage.submit_text(text, customer, request_type)
                show_triage_result(result)
            except ValidationError:
                st.error("Enter a description (up to 1000 characters) and a valid customer name.")
            except sqlite3.Error:
                logger.exception("Text triage failed")
                st.error("The request could not be saved. Check the application logs and try again.")


def show_triage_result(result):
    st.success(f"Decision: {result.decision.upper()} · Request ID: {result.request_id}")
    st.write(result.reason)
    if result.duplicate:
        st.info("This request matched an earlier submission; no new work items were created.")
    st.info("Shipping labels, refund tickets, and notifications are simulated. See Activity & monitoring.")


def reply_text(result) -> str:
    """Build the chat reply for a retrieval result. SQL stays in the audit trail."""
    if result.status == "escalate":
        return f"{result.message} A human-review work item was created (request {result.request_id})."
    if not result.rows:
        return f"{result.message} No matching records."
    return result.message


def render_chat(services, settings):
    st.subheader("Chat")
    st.caption("Ask in plain English, for example: orders for John Doe in January 2026; all orders for John Doe "
               "across all available history; returns for John Doe across all dates; stock for Wireless Mouse; "
               "account details for John Doe; recent refunds.")
    if services.retrieval is None:
        if not settings.ai_enabled:
            provider = "GitHub Copilot" if settings.ai_provider == "copilot" else "Azure OpenAI"
            st.error(f"{provider} is not configured because AI is disabled. "
                     "Set CASE_STUDY_AI_ENABLED=true in .env and restart the app.")
        elif settings.missing_azure_variables:
            missing = ", ".join(settings.missing_azure_variables)
            st.error(f"Azure OpenAI is not configured. Missing settings: {missing}. "
                     "Add them to .env and restart the app.")
        else:
            st.error("Azure OpenAI is enabled but unavailable. Check the configuration and restart the app.")
        return
    history = st.session_state.setdefault("chat_history", [])
    for entry in history:
        with st.chat_message(entry["role"]):
            st.markdown(entry["text"])
            if entry.get("rows"):
                st.dataframe(entry["rows"], hide_index=True)
    question = st.chat_input("Ask a support question")
    if question:
        result = None
        try:
            result = services.retrieval.search(question, date.today().year)
            text = reply_text(result)
        except ValidationError:
            text = "Enter a question of up to 500 characters."
        except sqlite3.Error:
            logger.exception("Chat search failed")
            text = "The search failed. Check the application logs and try again."
        rows = result.rows if result is not None and result.status == "completed" else None
        history.extend([{"role": "user", "text": question},
                        {"role": "assistant", "text": text, "rows": rows}])
        st.rerun()


def render_activity(services):
    st.subheader("Activity & monitoring")
    repo = services.repository
    requests = repo.list_requests()
    actions = repo.list_actions()
    notifications = repo.list_notifications()
    audit = repo.list_audit()
    average = average_processing_ms(audit)
    cols = st.columns(4)
    cols[0].metric("Requests", len(requests))
    cols[1].metric("Escalated", sum(r["decision"] == "escalate" for r in requests))
    cols[2].metric("Work items", len(actions))
    cols[3].metric("Avg triage processing", f"{average:.1f} ms" if average is not None else "N/A")
    for title, rows in (("Requests", requests), ("Work items", actions),
                        ("Dashboard notifications", notifications), ("Audit trail", audit)):
        st.markdown(f"#### {title}")
        if rows:
            st.dataframe(rows, hide_index=True)
        else:
            st.caption("No records yet.")


def render_demo_data(services):
    st.subheader("Add a demo order")
    st.caption("Seeded orders are dated January/February 2026. Add a recent delivered order to exercise approval.")
    with st.form("demo_order"):
        new_id = st.text_input("New order ID", placeholder="ORD-DEMO-1", key="d_id")
        new_customer = st.text_input("Customer", value="John Doe", key="d_customer")
        new_product = st.text_input("Product", value="Wireless Mouse", key="d_product")
        new_date = st.date_input("Order date", value=date.today(), key="d_date")
        new_status = st.selectbox("Status", ["delivered", "shipped", "pending"], key="d_status")
        new_amount = st.number_input("Amount", min_value=0.0, value=29.99, format="%.2f", key="d_amount")
        add = st.form_submit_button("Add order")
    if add:
        values = [new_id.strip(), new_customer.strip(), new_product.strip()]
        if not all(values) or any(len(value) > 200 for value in values):
            st.error("Order ID, customer, and product are required (maximum 200 characters each).")
        elif new_date > date.today():
            st.error("Order date cannot be in the future.")
        else:
            try:
                services.repository.add_order(values[0], values[1], new_date.isoformat(), values[2],
                                              new_status, new_amount)
                st.success("Demo order added.")
            except sqlite3.IntegrityError:
                st.error("Could not add the order; the order ID may already exist.")
            except sqlite3.Error:
                logger.exception("Could not add demo order")
                st.error("The order could not be saved. Check the application logs.")


def main():
    st.set_page_config(page_title="Support Agent Workspace", page_icon="📦", layout="wide")
    st.title("Support Agent Workspace")
    st.caption("Local demonstration · fictional data only")
    st.warning("Demo only: no authentication, real refunds, shipping labels, or emails. "
               "Customer records and policy are fictional.")
    try:
        settings = get_settings()
    except ValueError as exc:
        st.error(str(exc))
        st.stop()
    try:
        db, services = open_services(settings)
    except (sqlite3.Error, OSError):
        logger.exception("Could not initialize the database")
        st.error("Could not open the database. Check the configured path and permissions.")
        st.stop()
    try:
        triage_tab, chat_tab, activity_tab, data_tab = st.tabs(
            ["Return & refund", "Chat", "Activity & monitoring", "Demo data"])
        with triage_tab:
            render_triage(services)
        with chat_tab:
            render_chat(services, settings)
        with activity_tab:
            render_activity(services)
        with data_tab:
            render_demo_data(services)
    finally:
        db.close()


main()
