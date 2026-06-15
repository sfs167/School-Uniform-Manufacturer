from __future__ import annotations

import hmac
import os
import sys
import types
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

import altair as alt
import pandas as pd
import pyomo.environ as pyo
import streamlit as st


APP_DIR = Path(__file__).resolve().parent
PROJECT_DIR = APP_DIR.parent
MODEL_DIR = PROJECT_DIR / "nextmv_test"
DEFAULT_WORKBOOK = APP_DIR / "new2_clean_data_20_clients.xlsx"


def install_nextmv_stub() -> None:
    if "nextmv" not in sys.modules:
        sys.modules["nextmv"] = types.ModuleType("nextmv")


install_nextmv_stub()
sys.path.insert(0, str(MODEL_DIR))

from main import build_model, load_excel_data, model_summary, write_excel_solution  # noqa: E402


def get_auth_credentials() -> tuple[str, str]:
    try:
        auth = st.secrets.get("auth", {})
    except Exception:
        auth = {}
    username = str(auth.get("username") or os.getenv("APP_USERNAME", ""))
    password = str(auth.get("password") or os.getenv("APP_PASSWORD", ""))
    return username, password


def require_login() -> None:
    expected_username, expected_password = get_auth_credentials()
    if not expected_username or not expected_password:
        st.error("App login is not configured.")
        st.code(
            '[auth]\nusername = "your-username"\npassword = "your-password"',
            language="toml",
        )
        st.stop()

    if st.session_state.get("authenticated"):
        return

    st.title("SmartFactory Planner")
    st.caption("Sign in to continue.")
    with st.form("login_form"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in", type="primary")

    if submitted:
        username_ok = hmac.compare_digest(username, expected_username)
        password_ok = hmac.compare_digest(password, expected_password)
        if username_ok and password_ok:
            st.session_state.authenticated = True
            st.rerun()
        else:
            st.error("Invalid username or password.")
    st.stop()


def inject_theme() -> None:
    st.markdown(
        """
        <style>
        :root {
            --ink: #07152f;
            --muted: #5d6b82;
            --line: #e6eaf2;
            --green: #178a55;
        }
        .stApp { background: #f8fafd; color: var(--ink); }
        [data-testid="stHeader"] { background: rgba(248, 250, 253, 0.82); }
        [data-testid="stSidebar"] {
            background: linear-gradient(180deg, #f4f7fc 0%, #fbfcff 100%);
            border-right: 1px solid var(--line);
            min-width: 270px;
        }
        [data-testid="stSidebar"] p, [data-testid="stSidebar"] label { color: var(--ink); }
        .block-container {
            padding-top: 1.35rem;
            padding-left: 1.45rem;
            padding-right: 1.45rem;
            max-width: 1540px;
        }
        .app-title {
            display: flex;
            align-items: flex-start;
            justify-content: space-between;
            gap: 1rem;
            margin-bottom: 1rem;
        }
        .app-title h1 {
            margin: 0;
            color: #050b18;
            font-size: 2.3rem;
            line-height: 1.08;
            letter-spacing: 0;
        }
        .app-title p {
            margin: 0.45rem 0 0;
            color: var(--muted);
            font-size: 1rem;
        }
        .report-btn {
            border: 1px solid var(--line);
            border-radius: 6px;
            padding: 0.55rem 0.8rem;
            color: #111827;
            background: #fff;
            white-space: nowrap;
            font-size: 0.88rem;
        }
        .brand {
            display: grid;
            grid-template-columns: 40px 1fr;
            gap: 0.7rem;
            align-items: center;
            margin-bottom: 0.35rem;
        }
        .brand-mark {
            width: 40px;
            height: 40px;
            border-radius: 8px;
            background: linear-gradient(135deg, #1d4ed8, #60a5fa);
            color: #fff;
            display: grid;
            place-items: center;
            font-weight: 800;
        }
        .brand-name {
            font-weight: 800;
            font-size: 1.28rem;
            line-height: 1.05;
            color: var(--ink);
        }
        .sidebar-about {
            color: var(--muted);
            font-size: 0.86rem;
            margin: 0.65rem 0 1rem;
        }
        .side-status {
            background: #eaf8ef;
            border: 1px solid #cdebd8;
            border-radius: 8px;
            padding: 0.8rem;
            color: #12613b;
            font-size: 0.88rem;
            margin-top: 1rem;
        }
        .empty-state {
            background: #fff;
            border: 1px dashed #cfd8e6;
            border-radius: 8px;
            padding: 1.2rem 1.35rem;
            color: #42526b;
            margin-top: 0.4rem;
        }
        .empty-state strong {
            color: #07152f;
            display: block;
            font-size: 1.05rem;
            margin-bottom: 0.25rem;
        }
        .filter-strip {
            background: #ffffff;
            border: 1px solid var(--line);
            border-radius: 8px;
            padding: 0.8rem 0.9rem 0.2rem;
            margin-bottom: 0.85rem;
            box-shadow: 0 6px 18px rgba(15, 23, 42, 0.025);
        }
        .kpi-card {
            background: #fff;
            border: 1px solid var(--line);
            border-radius: 8px;
            min-height: 146px;
            padding: 1rem 1.05rem;
            margin-bottom: 0.85rem;
            box-shadow: 0 8px 22px rgba(15, 23, 42, 0.035);
        }
        .kpi-top { display: flex; align-items: center; gap: 0.75rem; }
        .kpi-icon {
            width: 42px;
            height: 42px;
            border-radius: 50%;
            display: grid;
            place-items: center;
            font-weight: 800;
            font-size: 1.25rem;
        }
        .blue { background: #e7f0ff; color: #1d64d8; }
        .green { background: #e8f7ec; color: #15803d; }
        .purple { background: #f0e8ff; color: #6d28d9; }
        .orange { background: #fff1df; color: #d97706; }
        .cyan { background: #e7f8fb; color: #0e7490; }
        .kpi-label { color: #20314b; font-size: 0.88rem; }
        .kpi-value {
            color: #050b18;
            font-size: 1.75rem;
            font-weight: 800;
            margin-top: 0.55rem;
        }
        .kpi-note { color: var(--muted); font-size: 0.86rem; margin-top: 0.15rem; }
        .kpi-change { color: var(--green); font-size: 0.82rem; margin-top: 0.75rem; }
        .info-strip {
            background: #eef6ff;
            border: 1px solid #cfe6ff;
            border-radius: 6px;
            color: #23415f;
            padding: 0.65rem 0.8rem;
            font-size: 0.84rem;
            margin-top: 0.2rem;
        }
        .stButton > button[kind="primary"] {
            background: linear-gradient(90deg, #2563eb, #3b63f4);
            border: 0;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def solve_locally(data: dict[str, Any]) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    periods = data["periods"]
    ij = data["ij"]
    solver = pyo.SolverFactory("highs")

    stage1_model = build_model(data)
    stage1_model.objective = pyo.Objective(
        expr=sum(stage1_model.lambd[i, j] for i, j in ij),
        sense=pyo.minimize,
    )
    stage1_results = solver.solve(stage1_model)
    stage1_lambda = sum(pyo.value(stage1_model.lambd[i, j]) for i, j in ij)
    stage1_completion = sum(
        t * pyo.value(stage1_model.Y[i, j, t]) for i, j in ij for t in periods
    )

    stage2_model = build_model(data)
    stage2_model.keep_lambda = pyo.Constraint(
        expr=sum(stage2_model.lambd[i, j] for i, j in ij) <= stage1_lambda + 1e-6
    )
    stage2_model.objective = pyo.Objective(
        expr=sum(stage2_model.Late[i, j] for i, j in ij),
        sense=pyo.minimize,
    )
    stage2_results = solver.solve(stage2_model)
    stage2_lambda = sum(pyo.value(stage2_model.lambd[i, j]) for i, j in ij)
    stage2_late_count = sum(pyo.value(stage2_model.Late[i, j]) for i, j in ij)
    stage2_completion = sum(
        t * pyo.value(stage2_model.Y[i, j, t]) for i, j in ij for t in periods
    )

    stage3_model = build_model(data)
    stage3_model.keep_lambda = pyo.Constraint(
        expr=sum(stage3_model.lambd[i, j] for i, j in ij) <= stage1_lambda + 1e-6
    )
    stage3_model.keep_late_count = pyo.Constraint(
        expr=sum(stage3_model.Late[i, j] for i, j in ij) <= stage2_late_count + 1e-6
    )
    stage3_model.objective = pyo.Objective(
        expr=stage3_model.Cash[max(periods)],
        sense=pyo.maximize,
    )
    stage3_results = solver.solve(stage3_model)
    stage3_lambda = sum(pyo.value(stage3_model.lambd[i, j]) for i, j in ij)
    stage3_completion = sum(
        t * pyo.value(stage3_model.Y[i, j, t]) for i, j in ij for t in periods
    )

    stage_models = {"Stage 1": stage1_model, "Stage 2": stage2_model, "Stage 3": stage3_model}
    stage_statuses = {
        "Stage 1": str(stage1_results.solver.termination_condition),
        "Stage 2": str(stage2_results.solver.termination_condition),
        "Stage 3": str(stage3_results.solver.termination_condition),
    }
    tables = model_summary(data, stage_models, stage_statuses)
    metrics = {
        "Stage 1 Total Delay": float(stage1_lambda),
        "Stage 1 Completion Sum": float(stage1_completion),
        "Stage 1 Cash_T": float(pyo.value(stage1_model.Cash[max(periods)])),
        "Stage 2 Total Delay": float(stage2_lambda),
        "Stage 2 Completion Sum": float(stage2_completion),
        "Stage 2 Cash_T": float(pyo.value(stage2_model.Cash[max(periods)])),
        "Stage 3 Total Delay": float(stage3_lambda),
        "Stage 3 Completion Sum": float(stage3_completion),
        "Stage 3 Cash_T": float(pyo.value(stage3_model.Cash[max(periods)])),
        "Total Orders": len(ij),
        "Time Periods": len(periods),
    }
    return tables, metrics


def load_data(uploaded_file) -> dict[str, Any]:
    if uploaded_file is None:
        return load_excel_data(DEFAULT_WORKBOOK)
    suffix = Path(uploaded_file.name).suffix or ".xlsx"
    with NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(uploaded_file.getbuffer())
        tmp_path = Path(tmp.name)
    try:
        return load_excel_data(tmp_path)
    finally:
        try:
            tmp_path.unlink()
        except OSError:
            pass


def workbook_source(uploaded_file) -> tuple[str, Path | Any]:
    if uploaded_file is None:
        return f"Default workbook: {DEFAULT_WORKBOOK.name}", DEFAULT_WORKBOOK
    return f"Uploaded workbook: {uploaded_file.name}", uploaded_file


def read_workbook_sheets(source: Path | Any) -> dict[str, pd.DataFrame]:
    excel = pd.ExcelFile(source)
    return {sheet: pd.read_excel(excel, sheet_name=sheet) for sheet in excel.sheet_names}


def workbook_key(uploaded_file) -> str:
    if uploaded_file is None:
        return f"default:{DEFAULT_WORKBOOK.stat().st_mtime_ns}"
    return f"upload:{uploaded_file.name}:{uploaded_file.size}"


def ensure_input_state(uploaded_file) -> None:
    key = workbook_key(uploaded_file)
    if st.session_state.get("input_workbook_key") == key and "input_sheets" in st.session_state:
        return
    _, source = workbook_source(uploaded_file)
    st.session_state.input_sheets = read_workbook_sheets(source)
    st.session_state.input_workbook_key = key
    st.session_state.local_tables = None
    st.session_state.local_metrics = None


def workbook_bytes_from_sheets(sheets: dict[str, pd.DataFrame]) -> bytes:
    with NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp:
        tmp_path = Path(tmp.name)
    try:
        with pd.ExcelWriter(tmp_path, engine="openpyxl") as writer:
            for sheet_name, df in sheets.items():
                df.to_excel(writer, sheet_name=sheet_name, index=False)
        return tmp_path.read_bytes()
    finally:
        try:
            tmp_path.unlink()
        except OSError:
            pass


def load_data_from_input_state() -> dict[str, Any]:
    with NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp:
        tmp_path = Path(tmp.name)
    try:
        with pd.ExcelWriter(tmp_path, engine="openpyxl") as writer:
            for sheet_name, df in st.session_state.input_sheets.items():
                df.to_excel(writer, sheet_name=sheet_name, index=False)
        return load_excel_data(tmp_path)
    finally:
        try:
            tmp_path.unlink()
        except OSError:
            pass


def excel_bytes(tables: dict[str, pd.DataFrame]) -> bytes:
    with NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp:
        tmp_path = Path(tmp.name)
    try:
        write_excel_solution(str(tmp_path), tables)
        return tmp_path.read_bytes()
    finally:
        try:
            tmp_path.unlink()
        except OSError:
            pass


def order_summary_from_tables(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    orders = tables.get("Orders Summary", pd.DataFrame()).copy()
    if orders.empty:
        return orders
    orders["Client"] = orders["Client"].astype(str)
    orders["Product"] = orders["Product"].astype(str)
    orders["Order"] = orders["Client"] + "-" + orders["Product"]
    orders["Delay (weeks)"] = pd.to_numeric(orders["Stage3 Delay"], errors="coerce").fillna(0.0)
    orders["Status"] = orders["Delay (weeks)"].apply(
        lambda delay: "On Time" if delay <= 1e-9 else "Slight Delay" if delay <= 1.0 else "Delayed"
    )
    return orders


def cash_from_tables(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    cash = tables.get("Cash Summary", pd.DataFrame()).copy()
    if cash.empty:
        return cash
    return cash.rename(
        columns={
            "Period": "Week",
            "Cash": "Cash Balance",
            "PendCash": "Pending Cash",
            "OrderCash": "Order Cash",
        }
    )


def schedule_from_tables(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    flow = tables.get("Flow Summary", pd.DataFrame())
    orders = order_summary_from_tables(tables)
    if flow.empty or orders.empty:
        return pd.DataFrame()

    rows = []
    for _, order in orders.iterrows():
        client = order["Client"]
        product = order["Product"]
        label = order["Order"]
        subset = flow[(flow["Client"].astype(str) == client) & (flow["Product"].astype(str) == product)]
        events = [
            ("Order", "Ordered Quantity"),
            ("Production", "Production Quantity"),
            ("Delivery", "Delivered_Quantity"),
        ]
        for stage, column in events:
            event_rows = subset[pd.to_numeric(subset[column], errors="coerce").fillna(0.0) > 1e-9]
            if event_rows.empty:
                continue
            start = float(event_rows["Period"].min())
            end = float(event_rows["Period"].max())
            rows.append(
                {
                    "Client": client,
                    "Product": product,
                    "Order": label,
                    "Stage": stage,
                    "Start": start,
                    "End": max(end, start + 0.35),
                    "Actual End": end,
                    "Due": order["Due"],
                    "Grace": order["Grace"],
                    "Delay": order["Stage3 Delay"],
                }
            )
    return pd.DataFrame(rows)


def filter_views(summary: pd.DataFrame, schedule: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    if summary.empty:
        return summary, schedule
    st.markdown('<div class="filter-strip">', unsafe_allow_html=True)
    col1, col2, _ = st.columns([1, 1, 2])
    with col1:
        clients = st.multiselect("Client", sorted(summary["Client"].unique()), placeholder="All clients")
    with col2:
        products = st.multiselect("Product", sorted(summary["Product"].unique()), placeholder="All products")
    st.markdown("</div>", unsafe_allow_html=True)
    filtered_summary = summary
    filtered_schedule = schedule
    if clients:
        filtered_summary = filtered_summary[filtered_summary["Client"].isin(clients)]
        filtered_schedule = filtered_schedule[filtered_schedule["Client"].isin(clients)]
    if products:
        filtered_summary = filtered_summary[filtered_summary["Product"].isin(products)]
        filtered_schedule = filtered_schedule[filtered_schedule["Product"].isin(products)]
    return filtered_summary, filtered_schedule


def render_title() -> None:
    st.markdown(
        """
        <div class="app-title">
            <div>
                <h1>Production Planning & Cash Flow Optimizer</h1>
                <p>Runs the Pyomo/HiGHS model locally in Streamlit without Nextmv credentials</p>
            </div>
            <div class="report-btn">Local Solver</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_empty_dashboard() -> None:
    st.markdown(
        """
        <div class="empty-state">
            <strong>No optimization run loaded</strong>
            Upload an Excel workbook if needed, then click Run Local Optimization. Results will appear here after the local solve finishes.
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_kpis(metrics: dict[str, Any]) -> None:
    cards = [
        ("T", "Total Delay", f"{metrics['Stage 3 Total Delay']:.2f}", "Stage 3 lambda", "Local Pyomo result", "blue"),
        ("R", "Ending Cash", f"Rs {metrics['Stage 3 Cash_T']:,.0f}", "Cash_T", "Maximized in Stage 3", "green"),
        ("C", "Orders", f"{metrics['Total Orders']}", "scheduled orders", "All input orders", "purple"),
        ("A", "Completion Sum", f"{metrics['Stage 3 Completion Sum']:,.0f}", "Stage 3", "Solver output", "orange"),
        ("M", "Periods", f"{metrics['Time Periods']}", "planning horizon", "Weeks", "cyan"),
    ]
    columns = st.columns(5)
    for column, (icon, label, value, note, change, color) in zip(columns, cards):
        column.markdown(
            f"""<div class="kpi-card">
<div class="kpi-top">
<div class="kpi-icon {color}">{icon}</div>
<div class="kpi-label">{label}</div>
</div>
<div class="kpi-value">{value}</div>
<div class="kpi-note">{note}</div>
<div class="kpi-change">{change}</div>
</div>""",
            unsafe_allow_html=True,
        )


def render_order_table(summary: pd.DataFrame) -> None:
    with st.container(border=True):
        st.markdown("### Order Summary")
        if summary.empty:
            st.info("No orders match the selected filters.")
            return
        columns = [
            "Order",
            "Client",
            "Product",
            "Due",
            "Grace",
            "Stage3 Completion",
            "Stage3 Delivery",
            "Stage3 Delay",
            "Status",
        ]
        display = summary[[column for column in columns if column in summary.columns]]
        st.dataframe(display, use_container_width=True, hide_index=True)


def render_gantt(schedule: pd.DataFrame) -> None:
    with st.container(border=True, height=560):
        st.markdown("### Production Schedule (Gantt Chart)")
        if schedule.empty:
            st.info("No schedule rows match the selected filters.")
            return
        order_sort = list(
            schedule[["Client", "Product", "Order"]]
            .drop_duplicates()
            .sort_values(["Client", "Product"])["Order"]
        )
        bars = (
            alt.Chart(schedule)
            .mark_bar(height=18, cornerRadius=2)
            .encode(
                x=alt.X("Start:Q", title="Time (Weeks)"),
                x2="End:Q",
                y=alt.Y("Order:N", sort=order_sort, title="Order"),
                color=alt.Color(
                    "Stage:N",
                    scale=alt.Scale(range=["#3b8eea", "#8a5bd7", "#51bf78"]),
                    legend=alt.Legend(orient="bottom"),
                ),
                tooltip=[
                    "Client:N",
                    "Product:N",
                    "Order:N",
                    "Stage:N",
                    alt.Tooltip("Start:Q", title="Start Week", format=".0f"),
                    alt.Tooltip("Actual End:Q", title="End Week", format=".0f"),
                    alt.Tooltip("Due:Q", title="Due Week", format=".0f"),
                    alt.Tooltip("Grace:Q", title="Grace", format=".0f"),
                    alt.Tooltip("Delay:Q", title="Delay", format=".2f"),
                ],
            )
        )
        due_ticks = (
            alt.Chart(schedule.drop_duplicates("Order"))
            .mark_tick(color="#dc2626", thickness=2, size=30)
            .encode(
                x=alt.X("Due:Q"),
                y=alt.Y("Order:N", sort=order_sort),
                tooltip=[
                    "Order:N",
                    alt.Tooltip("Due:Q", title="Due Week", format=".0f"),
                    alt.Tooltip("Grace:Q", title="Grace", format=".0f"),
                ],
            )
        )
        chart = (bars + due_ticks).properties(
            height=max(460, 38 * len(order_sort) + 90)
        )
        st.altair_chart(chart, use_container_width=True)


def render_order_status_chart(summary: pd.DataFrame) -> None:
    with st.container(border=True, height=430):
        st.markdown("### Order Status")
        if summary.empty:
            st.info("No orders match the selected filters.")
            return
        summary = summary.sort_values(["Stage3 Delay", "Client", "Product"], ascending=[False, True, True])
        order_sort = list(summary["Order"])
        chart = (
            alt.Chart(summary)
            .mark_bar(cornerRadius=2)
            .encode(
                x=alt.X("Stage3 Delay:Q", title="Stage 3 Delay"),
                y=alt.Y("Order:N", sort=order_sort, title="Order"),
                color=alt.Color(
                    "Status:N",
                    scale=alt.Scale(domain=["On Time", "Slight Delay", "Delayed"], range=["#22a06b", "#f59e0b", "#dc2626"]),
                    legend=alt.Legend(orient="top"),
                ),
                tooltip=[
                    "Client:N",
                    "Product:N",
                    "Order:N",
                    "Status:N",
                    alt.Tooltip("Stage3 Delay:Q", title="Delay", format=".2f"),
                    alt.Tooltip("Due:Q", title="Due", format=".0f"),
                    alt.Tooltip("Stage3 Delivery:Q", title="Delivery", format=".0f"),
                ],
            )
            .properties(height=max(300, min(760, 24 * len(summary) + 80)))
        )
        st.altair_chart(chart, use_container_width=True)


def render_due_completion_chart(summary: pd.DataFrame) -> None:
    with st.container(border=True, height=430):
        st.markdown("### Due vs Completion")
        if summary.empty:
            st.info("No orders match the selected filters.")
            return
        order_sort = list(summary.sort_values(["Due", "Order"])["Order"])
        due_points = (
            alt.Chart(summary)
            .mark_circle(size=80, color="#2563eb")
            .encode(
                x=alt.X("Due:Q", title="Week"),
                y=alt.Y("Order:N", sort=order_sort, title="Order"),
                tooltip=["Order:N", alt.Tooltip("Due:Q", format=".0f")],
            )
        )
        completion_points = (
            alt.Chart(summary)
            .mark_square(size=90, color="#22a06b")
            .encode(
                x=alt.X("Stage3 Delivery:Q", title="Week"),
                y=alt.Y("Order:N", sort=order_sort, title="Order"),
                tooltip=[
                    "Client:N",
                    "Product:N",
                    "Order:N",
                    alt.Tooltip("Due:Q", title="Due", format=".0f"),
                    alt.Tooltip("Stage3 Delivery:Q", title="Delivery", format=".0f"),
                    alt.Tooltip("Stage3 Delay:Q", title="Delay", format=".2f"),
                ],
            )
        )
        connector = (
            alt.Chart(summary)
            .mark_rule(color="#cbd5e1", strokeWidth=1)
            .encode(x="Due:Q", x2="Stage3 Delivery:Q", y=alt.Y("Order:N", sort=order_sort))
        )
        st.altair_chart(
            (connector + due_points + completion_points).properties(height=max(280, min(560, 20 * len(summary) + 90))),
            use_container_width=True,
        )
        st.caption("Circle = due week, square = Stage 3 delivery week.")


def render_cash_chart(cash: pd.DataFrame) -> None:
    with st.container(border=True, height=430):
        st.markdown("### Cash Flow Over Time")
        if cash.empty:
            st.info("No cash summary is available.")
            return
        melted = cash.melt("Week", var_name="Metric", value_name="Amount")
        chart = (
            alt.Chart(melted)
            .mark_line(point=True)
            .encode(
                x=alt.X("Week:Q", title="Time (Weeks)"),
                y=alt.Y("Amount:Q"),
                color=alt.Color("Metric:N", legend=alt.Legend(orient="top")),
                tooltip=[
                    alt.Tooltip("Week:Q", format=".0f"),
                    "Metric:N",
                    alt.Tooltip("Amount:Q", format=",.0f"),
                ],
            )
            .properties(height=270)
        )
        st.altair_chart(chart, use_container_width=True)


def render_cash_details(cash: pd.DataFrame) -> None:
    with st.container(border=True, height=430):
        st.markdown("### Cash Details")
        st.dataframe(cash, use_container_width=True, hide_index=True, height=340)


def render_input_data(uploaded_file) -> None:
    label, _ = workbook_source(uploaded_file)
    st.subheader("Input Data")
    st.caption(label)
    sheets = st.session_state.get("input_sheets", {})
    if not sheets:
        st.info("No input sheets are loaded.")
        return

    tabs = st.tabs(list(sheets.keys()))
    for tab, (sheet_name, df) in zip(tabs, sheets.items()):
        with tab:
            edited = st.data_editor(
                df,
                use_container_width=True,
                hide_index=True,
                num_rows="dynamic",
                key=f"input_editor_{sheet_name}",
            )
            st.session_state.input_sheets[sheet_name] = edited
            st.caption(f"{sheet_name}: {len(df):,} rows, {len(df.columns):,} columns")
    st.download_button(
        "Download Edited Input Workbook",
        data=workbook_bytes_from_sheets(st.session_state.input_sheets),
        file_name="edited_input_workbook.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def render_dashboard(tables: dict[str, pd.DataFrame] | None, metrics: dict[str, Any] | None) -> None:
    if not tables or not metrics:
        render_empty_dashboard()
        return
    summary = order_summary_from_tables(tables)
    schedule = schedule_from_tables(tables)
    cash = cash_from_tables(tables)
    summary, schedule = filter_views(summary, schedule)
    render_kpis(metrics)
    left, right = st.columns([1.05, 1.35])
    with left:
        render_order_table(summary)
    with right:
        render_gantt(schedule)
    left, right = st.columns([1, 1])
    with left:
        render_order_status_chart(summary)
    with right:
        render_due_completion_chart(summary)
    left, right = st.columns([1, 1])
    with left:
        render_cash_chart(cash)
    with right:
        render_cash_details(cash)
    st.markdown(
        '<div class="info-strip">Dashboard values are from the local Pyomo/HiGHS solver run. No Nextmv credentials are used.</div>',
        unsafe_allow_html=True,
    )


def main() -> None:
    st.set_page_config(page_title="SmartFactory Planner Local", layout="wide")
    inject_theme()
    require_login()

    with st.sidebar:
        st.markdown(
            """
            <div class="brand">
                <div class="brand-mark">SF</div>
                <div class="brand-name">SmartFactory<br>Planner</div>
            </div>
            <div class="sidebar-about">Optimize production, minimize delays, maximize cash</div>
            """,
            unsafe_allow_html=True,
        )
        if st.button("Sign out", use_container_width=True):
            st.session_state.authenticated = False
            st.rerun()
        page = st.radio(
            "Navigation",
            ["Dashboard", "Input Data", "Schedule & Gantt", "Cash Flow", "Scenario Analysis", "Settings"],
            label_visibility="collapsed",
        )
        st.divider()
        uploaded_file = st.file_uploader("Excel input file", type=["xlsx"])
        st.caption("If no file is uploaded, the bundled default workbook is used.")
        ensure_input_state(uploaded_file)
        include_flow_summary = st.checkbox("Show flow summary", value=False)
        if st.button("Run Local Optimization", type="primary", use_container_width=True):
            with st.spinner("Solving locally with Pyomo and HiGHS..."):
                data = load_data_from_input_state()
                tables, metrics = solve_locally(data)
                st.session_state.local_tables = tables
                st.session_state.local_metrics = metrics

        if st.session_state.get("local_tables"):
            status_title = "Optimization Completed"
            status_detail = "Latest local solver result is loaded"
        else:
            status_title = "Ready To Optimize"
            status_detail = "Run local optimization to load dashboard results"
        st.markdown(
            f"""<div class="side-status">
<strong>{status_title}</strong><br>
{status_detail}
</div>""",
            unsafe_allow_html=True,
        )
        st.caption("No Nextmv API key, app ID, or cloud run is required.")

    render_title()

    tables = st.session_state.get("local_tables")
    metrics = st.session_state.get("local_metrics")

    if page == "Dashboard":
        render_dashboard(tables, metrics)
    elif page == "Input Data":
        render_input_data(uploaded_file)
    elif page == "Schedule & Gantt":
        if tables:
            summary = order_summary_from_tables(tables)
            schedule = schedule_from_tables(tables)
            summary, schedule = filter_views(summary, schedule)
            render_gantt(schedule)
            left, right = st.columns([1, 1])
            with left:
                render_order_status_chart(summary)
            with right:
                render_due_completion_chart(summary)
            render_order_table(summary)
        else:
            render_empty_dashboard()
    elif page == "Cash Flow":
        if tables:
            cash = cash_from_tables(tables)
            render_cash_chart(cash)
            render_cash_details(cash)
        else:
            render_empty_dashboard()
    elif page == "Scenario Analysis":
        if tables:
            st.dataframe(tables["Summary"], use_container_width=True, hide_index=True)
            st.dataframe(tables["Sensitivity Report"], use_container_width=True, hide_index=True)
        else:
            render_empty_dashboard()
    else:
        st.subheader("Settings")
        st.write("Execution mode: `local Pyomo/HiGHS`")
        st.write("Nextmv credentials: `not used`")
        st.write(f"Model source: `{MODEL_DIR / 'main.py'}`")
        st.write(f"Default workbook: `{DEFAULT_WORKBOOK}`")

    if tables:
        st.download_button(
            "Download Excel Report",
            data=excel_bytes(tables),
            file_name="local_textile_optimizer_results.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        with st.expander("Raw Local Output Tables"):
            st.subheader("Summary")
            st.dataframe(tables["Summary"], use_container_width=True, hide_index=True)
            st.subheader("Orders Summary")
            st.dataframe(tables["Orders Summary"], use_container_width=True, hide_index=True)
            st.subheader("Cash Summary")
            st.dataframe(tables["Cash Summary"], use_container_width=True, hide_index=True)
            if include_flow_summary:
                st.subheader("Flow Summary")
                st.dataframe(tables["Flow Summary"], use_container_width=True, hide_index=True)


if __name__ == "__main__":
    main()
