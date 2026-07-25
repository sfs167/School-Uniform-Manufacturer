from __future__ import annotations

import importlib.util
from collections import OrderedDict
import hashlib
from io import BytesIO
import json
import math
import re
import sys
import time
from pathlib import Path
from tempfile import gettempdir, NamedTemporaryFile
from threading import Lock
from typing import Any
from uuid import uuid4

import pandas as pd
from flask import jsonify, render_template, request, send_file, Flask


APP_DIR = Path(__file__).resolve().parent
PROJECT_DIR = APP_DIR.parent
MODEL_DIR = PROJECT_DIR / "nextmv_test"
DEFAULT_WORKBOOK = APP_DIR / "data" / "new2_clean_data_20_clients.xlsx"
SOLVER_TIME_LIMIT_SECONDS = 180.0
RELAXATION_TIME_LIMIT_SECONDS = 180.0
SOLVER_MIP_REL_GAP = 0.005
SOLVER_VERBOSE = True
MAX_CACHED_RUNS = 8

RUN_CACHE: OrderedDict[str, dict[str, Any]] = OrderedDict()
RUN_CACHE_LOCK = Lock()
SOLVE_LOCK = Lock()

STRESS_SCENARIOS = [
    {"id": "baseline", "name": "Baseline plan", "description": "Bundled operating plan."},
    {"id": "low_cash", "name": "Stress: Low opening cash", "description": "Opening cash reduced to Rs 5 L."},
    {"id": "tight_due", "name": "Stress: Tight due dates", "description": "All grace periods removed."},
    {"id": "high_demand", "name": "Stress: High demand", "description": "Demand and order values increased by 50%."},
    {"id": "mixed_progress", "name": "Stress: Mixed order progress", "description": "Orders begin at different operating stages."},
    {"id": "payment_delay", "name": "Stress: Long payment delays", "description": "Good and Bad client receipts are delayed further."},
    {"id": "large_batches", "name": "Stress: Large delivery batches", "description": "Higher individual and total dispatch minimums."},
    {"id": "combined", "name": "Stress: Combined pressure", "description": "Low cash, growth, tighter dates, delayed receipts, progress, and larger batches."},
]

MODEL_SHEETS = [
    "Clients-Products",
    "Orders",
    "PantGroups",
    "PaymentDelay",
    "ProductParams",
    "PendingCash",
    "Cash",
    "ValueTable",
    "OrderProgress",
]

SHEET_DEFAULTS: dict[str, dict[str, Any]] = {
    "Orders": {"OrderID": "A-shirt", "Client": "A", "Product": "shirt", "Demand": 1000, "Value": 100000, "OrderDay": 1, "Due": 8, "Grace": 2},
    "PantGroups": {"Client": "A", "PantGroup": "PF1"},
    "PaymentDelay": {"Client": "A", "PaymentDelay": 0},
    "ProductParams": {"Product": "shirt", "RMLead": 2, "RMCost": 100, "ContractCost": 35, "PipeTime": 3, "DeliveryTime": 1},
    "PendingCash": {"Client": "A", "Period": 1, "PendCash": 0},
    "Cash": {"Parameter": "Cash0", "Value": 5600000},
    "ValueTable": {"OrderID": "A-shirt", "Client": "A", "Product": "shirt", "CompletionCashPct": 0.5, "ReceivableValue": 50000},
    "OrderProgress": {
        "OrderID": "A-shirt",
        "Client": "A",
        "Product": "shirt",
        "CurrentStage": "Not Started",
        "Quantity": 0,
        "ExpectedAvailablePeriod": 1,
        "CashAlreadyPaid": 0,
        "Notes": "",
    },
    "Clients-Products": {
        "Clients": "A",
        "Products": "shirt",
        "Advance Clients": "A",
        "Good Clients": "",
        "Bad Clients": "",
        "base_cash": 5600000,
        "AdvanceCashPct": 0.5,
        "GoodCashPct": 0.3,
        "BadCashPct": 0.1,
        "AdvanceCompletionCashPct": 0.5,
        "GoodCompletionCashPct": 0.6,
        "BadCompletionCashPct": 0.6,
        "AdvanceDelayedCashPct": 0.0,
        "GoodDelayedCashPct": 0.1,
        "BadDelayedCashPct": 0.3,
        "MinimumOverallDeliveryQty": 500,
        "MinimumIndividualDeliveryQty": 500,
    },
}


def load_model_module():
    module_path = MODEL_DIR / "main.py"
    spec = importlib.util.spec_from_file_location("smartfactory_model", module_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load model module from {module_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["smartfactory_model"] = module
    spec.loader.exec_module(module)
    return module


model_module = load_model_module()
load_excel_data = model_module.load_excel_data
solve_three_stage = model_module.solve_three_stage
write_excel_solution = model_module.write_excel_solution

app = Flask(__name__)
app.logger.setLevel("INFO")


def acquire_server_instance_lock(port: int):
    lock_path = Path(gettempdir()) / f"smartfactory_flask_{port}.lock"
    lock_file = lock_path.open("a+b")
    if lock_file.tell() == 0:
        lock_file.write(b"0")
        lock_file.flush()
    lock_file.seek(0)
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock_file.close()
        raise RuntimeError(
            f"SmartFactory Flask is already running on port {port}. "
            "Use the existing http://127.0.0.1:5000 window or stop that server first."
        ) from None
    return lock_file


def clean_value(value: Any) -> Any:
    if pd.isna(value):
        return None
    if isinstance(value, float):
        if math.isfinite(value) and value.is_integer():
            return int(value)
        return value if math.isfinite(value) else None
    return value


def records(df: pd.DataFrame) -> list[dict[str, Any]]:
    if df.empty:
        return []
    clean = df.copy()
    return [
        {str(key): clean_value(value) for key, value in row.items()}
        for row in clean.to_dict(orient="records")
    ]


def workbook_fingerprint(sheets: dict[str, pd.DataFrame]) -> str:
    canonical = {
        str(sheet_name): {
            "columns": [str(column) for column in sheet.columns],
            "rows": records(sheet),
        }
        for sheet_name, sheet in sorted(sheets.items())
    }
    encoded = json.dumps(
        canonical,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


def add_missing_input_columns(sheet: str, df: pd.DataFrame) -> pd.DataFrame:
    normalized = df.copy()
    defaults = SHEET_DEFAULTS.get(sheet, {})
    if sheet == "Orders" and "OrderID" not in normalized.columns:
        if {"Client", "Product"}.issubset(normalized.columns):
            base = normalized["Client"].astype(str) + "-" + normalized["Product"].astype(str)
            dup_index = normalized.groupby(["Client", "Product"]).cumcount() + 1
            duplicated = normalized.duplicated(["Client", "Product"], keep=False)
            order_ids = base.where(~duplicated, base + "-" + dup_index.astype(str))
            normalized.insert(0, "OrderID", order_ids)
        else:
            normalized.insert(0, "OrderID", "")
    for column, default_value in defaults.items():
        if column not in normalized.columns:
            normalized[column] = pd.Series(
                [""] * len(normalized), index=normalized.index, dtype=object
            )
            if not normalized.empty:
                normalized.loc[normalized.index[0], column] = default_value
    return normalized


def workbook_payload(sheets: dict[str, pd.DataFrame]) -> dict[str, Any]:
    payload_sheets = dict(sheets)
    for sheet in MODEL_SHEETS:
        if sheet not in payload_sheets:
            payload_sheets[sheet] = pd.DataFrame(columns=list(SHEET_DEFAULTS.get(sheet, {}).keys()))
        payload_sheets[sheet] = add_missing_input_columns(sheet, payload_sheets[sheet])
    required_horizon = get_planning_horizon(payload_sheets)
    configured_horizon = get_configured_planning_horizon(
        payload_sheets, required_horizon
    )
    return {
        "sheets": {
            sheet: {
                "columns": list(df.columns),
                "rows": records(df),
                "defaultRow": SHEET_DEFAULTS.get(sheet, {column: "" for column in df.columns}),
            }
            for sheet, df in payload_sheets.items()
        },
        "relationships": workbook_relationships(sheets),
        "planningHorizon": configured_horizon,
        "minimumPlanningHorizon": required_horizon,
        "openingCash": get_opening_cash(payload_sheets),
    }


def sheets_from_payload(payload: str) -> dict[str, pd.DataFrame]:
    raw = json.loads(payload)
    sheets: dict[str, pd.DataFrame] = {}
    sheet_payload = raw.get("sheets", raw)
    for sheet in MODEL_SHEETS:
        value = sheet_payload.get(sheet, {})
        columns = value.get("columns", [])
        rows = value.get("rows", [])
        sheets[sheet] = pd.DataFrame(rows, columns=columns)
    return sheets


def workbook_relationships(sheets: dict[str, pd.DataFrame]) -> dict[str, Any]:
    orders = sheets.get("Orders", pd.DataFrame())
    product_params = sheets.get("ProductParams", pd.DataFrame())
    payment = sheets.get("PaymentDelay", pd.DataFrame())
    pant = sheets.get("PantGroups", pd.DataFrame())
    pending = sheets.get("PendingCash", pd.DataFrame())
    value_table = sheets.get("ValueTable", pd.DataFrame())
    clients_products = sheets.get("Clients-Products", pd.DataFrame())

    clients = sorted(set(orders.get("Client", pd.Series(dtype=str)).dropna().astype(str)))
    products = sorted(set(orders.get("Product", pd.Series(dtype=str)).dropna().astype(str)))
    if not clients_products.empty:
        if "Clients" in clients_products.columns:
            clients = sorted(set(clients) | set(clients_products["Clients"].dropna().astype(str)))
        if "Products" in clients_products.columns:
            products = sorted(set(products) | set(clients_products["Products"].dropna().astype(str)))

    related: dict[str, Any] = {"clients": clients, "products": products, "byClient": {}, "byProduct": {}, "byOrder": {}}
    for client in clients:
        related["byClient"][client] = {
            "orders": records(orders[orders.get("Client", pd.Series(dtype=str)).astype(str) == client]) if not orders.empty else [],
            "paymentDelay": records(payment[payment.get("Client", pd.Series(dtype=str)).astype(str) == client]) if not payment.empty else [],
            "pantGroup": records(pant[pant.get("Client", pd.Series(dtype=str)).astype(str) == client]) if not pant.empty else [],
            "pendingCash": records(pending[pending.get("Client", pd.Series(dtype=str)).astype(str) == client]) if not pending.empty else [],
        }
    for product in products:
        related["byProduct"][product] = {
            "orders": records(orders[orders.get("Product", pd.Series(dtype=str)).astype(str) == product]) if not orders.empty else [],
            "productParams": records(product_params[product_params.get("Product", pd.Series(dtype=str)).astype(str) == product]) if not product_params.empty else [],
        }
    if not orders.empty:
        for _, row in orders.iterrows():
            client = str(row.get("Client", ""))
            product = str(row.get("Product", ""))
            key = f"{client}-{product}"
            related["byOrder"][key] = {
                "order": {str(k): clean_value(v) for k, v in row.items()},
                "productParams": records(product_params[product_params.get("Product", pd.Series(dtype=str)).astype(str) == product]) if not product_params.empty else [],
                "paymentDelay": records(payment[payment.get("Client", pd.Series(dtype=str)).astype(str) == client]) if not payment.empty else [],
                "pantGroup": records(pant[pant.get("Client", pd.Series(dtype=str)).astype(str) == client]) if not pant.empty else [],
                "valueTable": records(value_table[
                    (value_table.get("Client", pd.Series(dtype=str)).astype(str) == client)
                    & (value_table.get("Product", pd.Series(dtype=str)).astype(str) == product)
                ]) if not value_table.empty else [],
            }
    return related


def read_workbook_sheets(path: Path) -> dict[str, pd.DataFrame]:
    excel = pd.ExcelFile(path)
    return {sheet: pd.read_excel(excel, sheet_name=sheet) for sheet in excel.sheet_names}


def set_scenario_cash_parameter(
    sheets: dict[str, pd.DataFrame], parameter: str, value: float
) -> None:
    cash = sheets.get("Cash", pd.DataFrame()).copy()
    if not {"Parameter", "Value"}.issubset(cash.columns):
        cash = pd.DataFrame(columns=["Parameter", "Value"])
    match = cash["Parameter"].fillna("").astype(str).str.strip().str.lower() == parameter.lower()
    if match.any():
        cash.loc[match, "Value"] = value
    else:
        cash = pd.concat(
            [cash, pd.DataFrame([{"Parameter": parameter, "Value": value}])],
            ignore_index=True,
        )
    sheets["Cash"] = cash


def set_global_client_product_value(
    sheets: dict[str, pd.DataFrame], column: str, value: float
) -> None:
    frame = sheets.get("Clients-Products", pd.DataFrame()).copy()
    if column not in frame.columns:
        frame[column] = pd.NA
    if frame.empty:
        frame = pd.DataFrame([{column: value}])
    else:
        frame[column] = pd.NA
        frame.loc[frame.index[0], column] = value
    sheets["Clients-Products"] = frame


def mixed_progress_rows(sheets: dict[str, pd.DataFrame]) -> pd.DataFrame:
    orders = sheets.get("Orders", pd.DataFrame()).head(6)
    stages = [
        ("Raw Material Ordered", 3, "Supplier order placed"),
        ("Raw Material Available", 1, "Material in stock"),
        ("In Production", 4, "Contractor work underway"),
        ("Production Ready", 1, "Awaiting dispatch"),
        ("Dispatched", 4, "In delivery"),
        ("Delivered", 1, "Cash already reflected in base cash"),
    ]
    rows = []
    for (_, order), (stage, period, note) in zip(orders.iterrows(), stages):
        demand = float(pd.to_numeric(pd.Series([order.get("Demand")]), errors="coerce").fillna(0).iloc[0])
        quantity = min(500.0, demand)
        rows.append(
            {
                "OrderID": order.get("OrderID", f"{order.get('Client')}-{order.get('Product')}"),
                "Client": order.get("Client", ""),
                "Product": order.get("Product", ""),
                "CurrentStage": stage,
                "Quantity": quantity,
                "ExpectedAvailablePeriod": period,
                "CashAlreadyPaid": 0,
                "Notes": note,
            }
        )
    return pd.DataFrame(rows, columns=list(SHEET_DEFAULTS["OrderProgress"].keys()))


def apply_stress_scenario(
    sheets: dict[str, pd.DataFrame], scenario_id: str
) -> dict[str, pd.DataFrame]:
    scenario_ids = {scenario["id"] for scenario in STRESS_SCENARIOS}
    if scenario_id not in scenario_ids:
        raise ValueError(f"Unknown stress scenario: {scenario_id}")
    result = {name: frame.copy(deep=True) for name, frame in sheets.items()}
    if scenario_id == "baseline":
        return result

    if scenario_id in {"low_cash", "combined"}:
        set_scenario_cash_parameter(result, "Cash0", 500_000)
        set_global_client_product_value(result, "base_cash", 500_000)

    orders = result.get("Orders", pd.DataFrame()).copy()
    if scenario_id in {"tight_due", "combined"} and not orders.empty:
        orders["Grace"] = 0
    if scenario_id in {"high_demand", "combined"} and not orders.empty:
        factor = 1.5 if scenario_id == "high_demand" else 1.25
        orders["Demand"] = (
            pd.to_numeric(orders["Demand"], errors="coerce").fillna(0)
            .mul(factor).div(50).round().mul(50).astype(int)
        )
        orders["Value"] = (
            pd.to_numeric(orders["Value"], errors="coerce").fillna(0).mul(factor).round().astype(int)
        )
    result["Orders"] = orders

    if scenario_id in {"mixed_progress", "combined"}:
        result["OrderProgress"] = mixed_progress_rows(result)

    if scenario_id in {"payment_delay", "combined"}:
        payment = result.get("PaymentDelay", pd.DataFrame()).copy()
        clients = result.get("Clients-Products", pd.DataFrame())
        good = set(clients.get("Good Clients", pd.Series(dtype=str)).dropna().astype(str))
        bad = set(clients.get("Bad Clients", pd.Series(dtype=str)).dropna().astype(str))
        delays = pd.to_numeric(payment.get("PaymentDelay", 0), errors="coerce").fillna(0)
        payment["PaymentDelay"] = [
            int(delay + (8 if str(client) in good else 12 if str(client) in bad else 0))
            for client, delay in zip(payment.get("Client", pd.Series(dtype=str)), delays)
        ]
        result["PaymentDelay"] = payment

    if scenario_id in {"large_batches", "combined"}:
        set_global_client_product_value(result, "MinimumIndividualDeliveryQty", 1_000)
        set_global_client_product_value(result, "MinimumOverallDeliveryQty", 5_000)

    required_horizon = get_planning_horizon(result)
    configured_horizon = get_configured_planning_horizon(result, required_horizon)
    if configured_horizon < required_horizon:
        set_scenario_cash_parameter(result, "TimeHorizon", required_horizon)
    return result


def write_workbook_sheets(sheets: dict[str, pd.DataFrame], path: Path) -> None:
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        for sheet, df in sheets.items():
            df.to_excel(writer, sheet_name=sheet, index=False)


def get_planning_horizon(sheets: dict[str, pd.DataFrame]) -> int:
    orders = sheets.get("Orders", pd.DataFrame())
    if orders.empty or "Due" not in orders.columns:
        return 32
    due = pd.to_numeric(orders["Due"], errors="coerce")
    grace = pd.to_numeric(orders.get("Grace", 0), errors="coerce").fillna(0)
    candidates = (due + grace).dropna().tolist()
    progress = sheets.get("OrderProgress", pd.DataFrame())
    if "ExpectedAvailablePeriod" in progress.columns:
        candidates.extend(
            pd.to_numeric(
                progress["ExpectedAvailablePeriod"], errors="coerce"
            ).dropna().tolist()
        )
    return int(max(candidates)) if candidates else 32


def get_cash_parameter(
    sheets: dict[str, pd.DataFrame], parameter: str, default: float | None = None
) -> float | None:
    cash = sheets.get("Cash", pd.DataFrame())
    return model_module.cash_parameter_value(cash, parameter, default)


def get_opening_cash(sheets: dict[str, pd.DataFrame]) -> float:
    clients_products = sheets.get("Clients-Products", pd.DataFrame())
    base_values = pd.to_numeric(
        clients_products.get("base_cash", pd.Series(dtype=float)),
        errors="coerce",
    ).dropna()
    fallback = float(base_values.iloc[0]) if not base_values.empty else 0.0
    return float(get_cash_parameter(sheets, "Cash0", fallback) or 0.0)


def get_configured_planning_horizon(
    sheets: dict[str, pd.DataFrame], default: int | None = None
) -> int:
    required = get_planning_horizon(sheets) if default is None else int(default)
    value = model_module.cash_parameter_value(
        sheets.get("Cash", pd.DataFrame()),
        ("TimeHorizon", "PlanningHorizon", "Horizon", "T"),
        required,
    )
    return int(value) if value is not None else required


def set_cash_parameter(
    cash: pd.DataFrame, parameter: str, value: float
) -> pd.DataFrame:
    updated = cash.copy()
    if "Parameter" not in updated.columns:
        updated["Parameter"] = pd.Series(
            [""] * len(updated), index=updated.index, dtype=object
        )
    if "Value" not in updated.columns:
        updated["Value"] = pd.Series(
            [None] * len(updated), index=updated.index, dtype=object
        )
    matches = updated["Parameter"].fillna("").astype(str).str.strip().str.lower() == parameter.lower()
    if matches.any():
        updated.loc[matches, "Value"] = value
    else:
        row = {column: None for column in updated.columns}
        row.update({"Parameter": parameter, "Value": value})
        updated = pd.concat([updated, pd.DataFrame([row])], ignore_index=True)
    return updated


def apply_high_level_inputs(
    sheets: dict[str, pd.DataFrame],
    opening_cash: float | None,
    planning_horizon: int | None,
) -> dict[str, pd.DataFrame]:
    updated = {sheet: df.copy() for sheet, df in sheets.items()}

    if opening_cash is not None:
        clients_products = updated.get("Clients-Products", pd.DataFrame()).copy()
        if "base_cash" not in clients_products.columns:
            clients_products["base_cash"] = pd.Series(
                [None] * len(clients_products),
                index=clients_products.index,
                dtype=object,
            )
        if clients_products.empty:
            clients_products.loc[0, "base_cash"] = opening_cash
        else:
            clients_products.loc[clients_products.index[0], "base_cash"] = opening_cash
        updated["Clients-Products"] = clients_products
        updated["Cash"] = set_cash_parameter(
            updated.get("Cash", pd.DataFrame()), "Cash0", opening_cash
        )

    if planning_horizon is not None:
        updated["Cash"] = set_cash_parameter(
            updated.get("Cash", pd.DataFrame()),
            "TimeHorizon",
            int(planning_horizon),
        )

    required_horizon = get_planning_horizon(updated)
    configured_horizon = get_configured_planning_horizon(updated, required_horizon)
    if configured_horizon < required_horizon:
        raise ValueError(
            f"Planning horizon is {configured_horizon} weeks, but Due + Grace "
            f"or order progress requires at least {required_horizon} weeks. "
            f"Use {required_horizon} weeks or more."
        )

    return updated


def workbook_path_from_request() -> tuple[Path, bool]:
    uploaded = request.files.get("workbook")
    if uploaded and uploaded.filename:
        suffix = Path(uploaded.filename).suffix or ".xlsx"
        tmp = NamedTemporaryFile(delete=False, suffix=suffix)
        uploaded.save(tmp.name)
        tmp.close()
        return Path(tmp.name), True
    return DEFAULT_WORKBOOK, False


def order_summary_from_tables(tables: dict[str, pd.DataFrame], sheets: dict[str, pd.DataFrame]) -> pd.DataFrame:
    orders = tables.get("Orders Summary", pd.DataFrame()).copy()
    if orders.empty:
        return orders

    orders["Order"] = orders["OrderID"].astype(str) if "OrderID" in orders.columns else orders["Client"].astype(str) + "-" + orders["Product"].astype(str)
    orders["Due + Grace"] = pd.to_numeric(orders["Due"], errors="coerce") + pd.to_numeric(
        orders["Grace"], errors="coerce"
    ).fillna(0)
    delivery_columns = [
        column for column in orders.columns
        if re.fullmatch(r"Stage\d+ Delivery", str(column))
    ]
    final_delivery_column = max(
        delivery_columns,
        key=lambda column: int(re.search(r"\d+", column).group()),
        default="Stage2 Delivery",
    )
    orders["Expected Completion Week"] = pd.to_numeric(
        orders.get(final_delivery_column), errors="coerce"
    )

    clients_products = sheets.get("Clients-Products", pd.DataFrame())
    priority_lookup: dict[str, str] = {}
    if not clients_products.empty:
        for column, priority in [
            ("Advance Clients", "Advance"),
            ("Good Clients", "Good"),
            ("Bad Clients", "Bad"),
        ]:
            if column in clients_products.columns:
                for client in clients_products[column].dropna().astype(str):
                    priority_lookup[client] = priority
    orders["Customer Priority"] = orders["Client"].astype(str).map(priority_lookup).fillna("Standard")

    delay = pd.to_numeric(orders.get("Delay (weeks)"), errors="coerce").fillna(0.0)
    delay = delay.mask(delay.abs() <= 1e-6, 0.0)
    orders["Delay (weeks)"] = delay
    if "Status" not in orders.columns:
        orders["Status"] = delay.apply(
            lambda value: "On Time" if value <= 0 else "Slight Delay" if value <= 1 else "Delayed"
        )
    return orders


def product_timing_maps(sheets: dict[str, pd.DataFrame]) -> tuple[dict[str, float], dict[str, float]]:
    product_params = sheets.get("ProductParams", pd.DataFrame())
    if product_params.empty or "Product" not in product_params.columns:
        return {}, {}

    def timing_map(column: str) -> dict[str, float]:
        if column not in product_params.columns:
            return {}
        values = product_params[["Product", column]].copy()
        values[column] = pd.to_numeric(values[column], errors="coerce").fillna(0.0)
        return values.set_index("Product")[column].to_dict()

    return timing_map("RMLead"), timing_map("PipeTime")


def schedule_from_tables(tables: dict[str, pd.DataFrame], sheets: dict[str, pd.DataFrame]) -> pd.DataFrame:
    flow = tables.get("Flow Summary", pd.DataFrame())
    orders = order_summary_from_tables(tables, sheets)
    if flow.empty or orders.empty:
        return pd.DataFrame()

    rm_lead, pipe_time = product_timing_maps(sheets)
    rows: list[dict[str, Any]] = []

    for _, order in orders.iterrows():
        client = str(order["Client"])
        product = str(order["Product"])
        label = str(order["Order"])
        if "OrderID" in flow.columns and "OrderID" in order.index:
            subset = flow[flow["OrderID"].astype(str) == str(order["OrderID"])]
        else:
            subset = flow[
                (flow["Client"].astype(str) == client)
                & (flow["Product"].astype(str) == product)
            ]
        stage_specs = [
            ("Material Ordered", "Ordered Quantity", 0.0),
            ("Raw Material Arrival", "Ordered Quantity", float(rm_lead.get(product, 0.0))),
            ("Raw Material Arrival", "Fixed RM Arrival", 0.0),
            ("Production Start", "Production Quantity", 0.0),
            ("Production Ready", "Production Quantity", float(pipe_time.get(product, 0.0))),
            ("Production Ready", "Fixed Production Ready", 0.0),
            ("Dispatch / Delivery", "Delivered_Quantity", 0.0),
            ("Dispatch / Delivery", "Fixed Delivered_Quantity", 0.0),
            ("Customer Delivery Complete", "Already Delivered Quantity", 0.0),
        ]
        for stage, column, offset in stage_specs:
            if column not in subset.columns:
                continue
            event_rows = subset[pd.to_numeric(subset[column], errors="coerce").fillna(0.0) > 1e-9]
            if event_rows.empty:
                continue
            event_rows = event_rows.copy()
            event_rows["Period"] = pd.to_numeric(event_rows["Period"], errors="coerce")
            event_rows[column] = pd.to_numeric(event_rows[column], errors="coerce").fillna(0.0)
            event_rows = event_rows.dropna(subset=["Period"]).sort_values("Period")
            for _, event in event_rows.iterrows():
                start = float(event["Period"]) + offset
                rows.append(
                    {
                        "order": label,
                        "client": client,
                        "product": product,
                        "stage": stage,
                        "start": start,
                        "end": start,
                        "quantity": float(event[column]),
                        "due": clean_value(order.get("Due")),
                        "dueGrace": clean_value(order.get("Due + Grace")),
                        "completion": clean_value(order.get("Expected Completion Week")),
                        "delay": clean_value(order.get("Delay (weeks)")),
                    }
                )

        completion = pd.to_numeric(pd.Series([order.get("Expected Completion Week")]), errors="coerce").iloc[0]
        if pd.notna(completion):
            rows.append(
                {
                    "order": label,
                    "client": client,
                    "product": product,
                    "stage": "Customer Delivery Complete",
                    "start": float(completion),
                    "end": float(completion) + 0.18,
                    "quantity": 0.0,
                    "due": clean_value(order.get("Due")),
                    "dueGrace": clean_value(order.get("Due + Grace")),
                    "completion": clean_value(completion),
                    "delay": clean_value(order.get("Delay (weeks)")),
                }
            )
    return pd.DataFrame(rows)


def cash_from_tables(tables: dict[str, pd.DataFrame], sheets: dict[str, pd.DataFrame]) -> pd.DataFrame:
    cash = tables.get("Cash Summary", pd.DataFrame()).copy()
    if cash.empty:
        return cash
    cash = cash.rename(
        columns={
            "Period": "week",
            "Cash": "cashBalance",
            "PendCash": "pendingCash",
            "OrderCash": "orderCash",
            "ImmediateCompletionCash": "immediateCompletionCash",
            "FutureReceipts": "futureReceipts",
            "Borrowing": "borrowing",
            "Cumulative Borrowing": "cumulativeBorrowing",
        }
    )
    pending = pd.to_numeric(cash["pendingCash"], errors="coerce").fillna(0.0)
    order_cash = pd.to_numeric(cash["orderCash"], errors="coerce").fillna(0.0)
    cash["immediateCompletionCash"] = pd.to_numeric(
        cash.get("immediateCompletionCash", 0.0), errors="coerce"
    ).fillna(0.0)
    cash["futureReceipts"] = pd.to_numeric(
        cash.get("futureReceipts", 0.0), errors="coerce"
    ).fillna(0.0)
    cash["borrowing"] = pd.to_numeric(
        cash.get("borrowing", 0.0), errors="coerce"
    ).fillna(0.0)
    cash["cumulativeBorrowing"] = pd.to_numeric(
        cash.get("cumulativeBorrowing", cash["borrowing"].cumsum()), errors="coerce"
    ).fillna(0.0)
    cash["cashIn"] = pending + order_cash

    flow = tables.get("Flow Summary", pd.DataFrame())
    product_params = sheets.get("ProductParams", pd.DataFrame())
    cash["rawMaterialPayment"] = 0.0
    cash["contractorPayment"] = 0.0
    if not flow.empty and not product_params.empty:
        rm_cost = pd.to_numeric(product_params.set_index("Product")["RMCost"], errors="coerce").fillna(0.0).to_dict()
        contractor_cost = pd.to_numeric(product_params.set_index("Product")["ContractCost"], errors="coerce").fillna(0.0).to_dict()
        flow_cost = flow.copy()
        flow_cost["Product"] = flow_cost["Product"].astype(str)
        flow_cost["rawMaterialPayment"] = pd.to_numeric(flow_cost["Ordered Quantity"], errors="coerce").fillna(0.0) * flow_cost["Product"].map(rm_cost).fillna(0.0)
        flow_cost["contractorPayment"] = pd.to_numeric(flow_cost["Production Quantity"], errors="coerce").fillna(0.0) * flow_cost["Product"].map(contractor_cost).fillna(0.0)
        payments = flow_cost.groupby("Period", as_index=False)[["rawMaterialPayment", "contractorPayment"]].sum()
        cash = cash.merge(payments, left_on="week", right_on="Period", how="left", suffixes=("", "_calc"))
        cash["rawMaterialPayment"] = pd.to_numeric(cash["rawMaterialPayment_calc"], errors="coerce").fillna(0.0)
        cash["contractorPayment"] = pd.to_numeric(cash["contractorPayment_calc"], errors="coerce").fillna(0.0)
        cash = cash.drop(columns=[column for column in ["Period", "rawMaterialPayment_calc", "contractorPayment_calc"] if column in cash.columns])
    cash["cashOut"] = cash["rawMaterialPayment"] + cash["contractorPayment"]
    return cash[[
        "week", "cashBalance", "cashIn", "cashOut", "rawMaterialPayment",
        "contractorPayment", "pendingCash", "immediateCompletionCash",
        "futureReceipts", "orderCash", "borrowing", "cumulativeBorrowing",
    ]]


def build_response(tables: dict[str, pd.DataFrame], metrics: dict[str, Any], sheets: dict[str, pd.DataFrame]) -> dict[str, Any]:
    orders = order_summary_from_tables(tables, sheets)
    schedule = schedule_from_tables(tables, sheets)
    cash = cash_from_tables(tables, sheets)

    total_orders = len(orders)
    on_time = int((orders.get("Status") == "On Time").sum()) if not orders.empty else 0
    latest_cash = float(pd.to_numeric(cash["cashBalance"], errors="coerce").fillna(0).iloc[-1]) if not cash.empty else 0.0
    total_delay = float(pd.to_numeric(orders.get("Delay (weeks)"), errors="coerce").fillna(0.0).sum()) if not orders.empty else 0.0
    avg_delay = total_delay / total_orders if total_orders else 0.0
    minimum_borrowing = float(metrics.get("Minimum Borrowing Required", 0.0) or 0.0)

    status_counts = (
        orders.groupby("Status", as_index=False).size().rename(columns={"size": "orders"})
        if not orders.empty else pd.DataFrame(columns=["Status", "orders"])
    )
    cash_overview = pd.DataFrame(
        [
            {"metric": "Cash In", "amount": float(cash["cashIn"].sum()) if not cash.empty else 0.0},
            {"metric": "Cash Out", "amount": float(cash["cashOut"].sum()) if not cash.empty else 0.0},
            {"metric": "Ending Cash", "amount": latest_cash},
            {"metric": "Pending Cash", "amount": float(cash["pendingCash"].sum()) if not cash.empty else 0.0},
            {"metric": "Borrowing", "amount": minimum_borrowing},
        ]
    )

    order_columns = [
        "Order",
        "OrderID",
        "Client",
        "Product",
        "Customer Priority",
        "Demand",
        "Remaining Raw Order Qty",
        "Already Delivered Qty",
        "Remaining Delivery Qty",
        "Due",
        "Grace",
        "Due + Grace",
        "Expected Completion Week",
        "Delay (weeks)",
        "Status",
    ]
    return {
        "kpis": {
            "totalDelay": total_delay,
            "endingCash": latest_cash,
            "ordersCompleted": total_orders,
            "ordersTotal": total_orders,
            "onTimeOrders": on_time,
            "avgDelay": avg_delay,
            "maxCashOut": float(cash["cashOut"].max()) if not cash.empty else 0.0,
            "minimumBorrowing": minimum_borrowing,
            "borrowingActivated": bool(metrics.get("Borrowing Fallback Activated", False)),
            "solveSeconds": float(metrics.get("Solve Hierarchy Seconds", 0.0) or 0.0),
            "stage1Seconds": float(metrics.get("Stage 1 Solve Seconds", 0.0) or 0.0),
            "stage2Seconds": float(metrics.get("Stage 2 Solve Seconds", 0.0) or 0.0),
            "stage3Seconds": float(metrics.get("Stage 3 Solve Seconds", 0.0) or 0.0),
            "stage4Seconds": float(metrics.get("Stage 4 Solve Seconds", 0.0) or 0.0),
        },
        "statusMix": records(status_counts.rename(columns={"Status": "status"})),
        "cashOverview": records(cash_overview),
        "cashFlow": records(cash),
        "futureReceipts": records(tables.get("Future Receipts", pd.DataFrame())),
        "borrowingSummary": records(tables.get("Borrowing Summary", pd.DataFrame())),
        "schedule": records(schedule),
        "orders": records(orders[[column for column in order_columns if column in orders.columns]]),
        "summary": records(tables.get("Summary", pd.DataFrame())),
        "workbook": workbook_payload(sheets),
    }


def prepared_sheets_from_request() -> tuple[dict[str, pd.DataFrame], Path, bool]:
    workbook_path, is_temp = workbook_path_from_request()
    workbook_json = request.form.get("workbookJson")
    sheets = sheets_from_payload(workbook_json) if workbook_json else read_workbook_sheets(workbook_path)
    opening_cash = request.form.get("openingCash")
    planning_horizon = request.form.get("planningHorizon")
    updated_sheets = apply_high_level_inputs(
        sheets,
        float(opening_cash) if opening_cash else None,
        int(float(planning_horizon)) if planning_horizon else None,
    )
    return updated_sheets, workbook_path, is_temp


def solve_prepared_sheets(updated_sheets: dict[str, pd.DataFrame]) -> tuple[dict[str, pd.DataFrame], dict[str, Any], Path]:
    with NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp:
        prepared_path = Path(tmp.name)
    write_workbook_sheets(updated_sheets, prepared_path)
    data = load_excel_data(prepared_path)
    tables, metrics = solve_three_stage(
        data,
        solver_time_limit=SOLVER_TIME_LIMIT_SECONDS,
        relaxation_time_limit=RELAXATION_TIME_LIMIT_SECONDS,
        solver_mip_rel_gap=SOLVER_MIP_REL_GAP,
        verbose=SOLVER_VERBOSE,
        stage3_warm_start=False,
    )
    return tables, metrics, prepared_path


def current_progress_report(
    sheets: dict[str, pd.DataFrame], tables: dict[str, pd.DataFrame]
) -> pd.DataFrame:
    orders = add_missing_input_columns(
        "Orders", sheets.get("Orders", pd.DataFrame())
    ).copy()
    progress = add_missing_input_columns(
        "OrderProgress", sheets.get("OrderProgress", pd.DataFrame())
    ).copy()
    solved_orders = tables.get("Orders Summary", pd.DataFrame()).copy()
    if orders.empty:
        return pd.DataFrame()

    progress_rows: dict[str, dict[str, Any]] = {}
    for _, row in progress.iterrows():
        order_id = str(row.get("OrderID", "")).strip()
        if not order_id:
            order_id = f"{row.get('Client', '')}-{row.get('Product', '')}"
        quantity = float(
            pd.to_numeric(pd.Series([row.get("Quantity")]), errors="coerce")
            .fillna(0)
            .iloc[0]
        )
        if quantity <= 0:
            continue
        item = progress_rows.setdefault(
            order_id,
            {"stages": [], "quantity": 0.0, "expected": [], "cash_paid": 0.0, "notes": []},
        )
        stage = str(row.get("CurrentStage", "Not Started") or "Not Started")
        if stage not in item["stages"]:
            item["stages"].append(stage)
        item["quantity"] += quantity
        expected = pd.to_numeric(
            pd.Series([row.get("ExpectedAvailablePeriod")]), errors="coerce"
        ).iloc[0]
        if pd.notna(expected):
            item["expected"].append(int(expected))
        item["cash_paid"] += float(
            pd.to_numeric(pd.Series([row.get("CashAlreadyPaid")]), errors="coerce")
            .fillna(0)
            .iloc[0]
        )
        note = str(row.get("Notes", "") or "").strip()
        if note and note not in item["notes"]:
            item["notes"].append(note)

    solved_by_id = (
        solved_orders.set_index("OrderID").to_dict(orient="index")
        if not solved_orders.empty and "OrderID" in solved_orders.columns
        else {}
    )
    report_rows = []
    for _, order in orders.iterrows():
        order_id = str(order.get("OrderID", "")).strip()
        demand = float(
            pd.to_numeric(pd.Series([order.get("Demand")]), errors="coerce")
            .fillna(0)
            .iloc[0]
        )
        item = progress_rows.get(order_id)
        progressed = min(demand, item["quantity"]) if item else 0.0
        solved = solved_by_id.get(order_id, {})
        report_rows.append(
            {
                "OrderID": order_id,
                "Client": order.get("Client", ""),
                "Product": order.get("Product", ""),
                "Demand": demand,
                "Current Status": " + ".join(item["stages"]) if item else "Not Started",
                "Already Progressed Qty": progressed,
                "Progress %": (100.0 * progressed / demand) if demand > 0 else 0.0,
                "Input Remaining Qty": max(0.0, demand - progressed),
                "Expected Available Week": max(item["expected"]) if item and item["expected"] else None,
                "Cash Already Paid": item["cash_paid"] if item else 0.0,
                "Model Remaining Raw Order Qty": solved.get("Remaining Raw Order Qty"),
                "Already Delivered Qty": solved.get("Already Delivered Qty", 0.0),
                "Model Remaining Delivery Qty": solved.get("Remaining Delivery Qty"),
                "Planned Delivery Week": next(
                    (
                        solved[column]
                        for column in ("Stage4 Delivery", "Stage3 Delivery", "Stage2 Delivery")
                        if column in solved and pd.notna(solved[column])
                    ),
                    None,
                ),
                "Notes": "; ".join(item["notes"]) if item else "",
            }
        )
    return pd.DataFrame(report_rows)


def run_overview_report(
    sheets: dict[str, pd.DataFrame], tables: dict[str, pd.DataFrame], metrics: dict[str, Any]
) -> pd.DataFrame:
    progress = current_progress_report(sheets, tables)
    orders = sheets.get("Orders", pd.DataFrame())
    values = [
        ("Report scope", "Exact optimization run shown in the dashboard"),
        ("Orders", len(orders)),
        ("Orders with existing progress", int((progress.get("Already Progressed Qty", pd.Series(dtype=float)) > 0).sum())),
        ("Quantity already progressed", float(progress.get("Already Progressed Qty", pd.Series(dtype=float)).sum())),
        ("Opening cash (Rs)", get_opening_cash(sheets)),
        ("Planning horizon (weeks)", get_configured_planning_horizon(sheets, get_planning_horizon(sheets))),
        ("Borrowing fallback activated", bool(metrics.get("Borrowing Fallback Activated", False))),
        ("Minimum borrowing required (Rs)", float(metrics.get("Minimum Borrowing Required", 0.0) or 0.0)),
        ("Solve hierarchy seconds", float(metrics.get("Solve Hierarchy Seconds", 0.0) or 0.0)),
    ]
    return pd.DataFrame(values, columns=["Metric", "Value"])


def export_tables_for_run(
    tables: dict[str, pd.DataFrame], metrics: dict[str, Any], sheets: dict[str, pd.DataFrame]
) -> dict[str, pd.DataFrame]:
    export_tables: dict[str, pd.DataFrame] = {
        "Run Overview": run_overview_report(sheets, tables, metrics),
        "Current Progress": current_progress_report(sheets, tables),
    }
    export_tables.update(tables)
    for sheet_name, sheet_df in sheets.items():
        export_tables[f"Input_{sheet_name}"] = sheet_df
    return export_tables


def cache_solved_run(
    tables: dict[str, pd.DataFrame], metrics: dict[str, Any], sheets: dict[str, pd.DataFrame]
) -> str:
    run_id = uuid4().hex
    with RUN_CACHE_LOCK:
        RUN_CACHE[run_id] = {
            "tables": tables,
            "metrics": metrics,
            "sheets": sheets,
            "excel": None,
        }
        RUN_CACHE.move_to_end(run_id)
        while len(RUN_CACHE) > MAX_CACHED_RUNS:
            RUN_CACHE.popitem(last=False)
    return run_id


def cached_run(run_id: str) -> dict[str, Any] | None:
    with RUN_CACHE_LOCK:
        item = RUN_CACHE.get(run_id)
        if item is not None:
            RUN_CACHE.move_to_end(run_id)
        return item


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/defaults")
def defaults():
    sheets = read_workbook_sheets(DEFAULT_WORKBOOK)
    required_horizon = get_planning_horizon(sheets)
    return jsonify(
        {
            "planningHorizon": get_configured_planning_horizon(
                sheets, required_horizon
            ),
            "minimumPlanningHorizon": required_horizon,
            "openingCash": get_opening_cash(sheets),
            "workbook": DEFAULT_WORKBOOK.name,
            "inputWorkbook": workbook_payload(sheets),
        }
    )


@app.get("/api/scenarios")
def scenarios():
    return jsonify({"scenarios": STRESS_SCENARIOS})


@app.get("/api/scenarios/<scenario_id>")
def scenario_workbook(scenario_id: str):
    try:
        sheets = apply_stress_scenario(read_workbook_sheets(DEFAULT_WORKBOOK), scenario_id)
        return jsonify(
            {
                "scenario": scenario_id,
                "inputWorkbook": workbook_payload(sheets),
            }
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404


@app.route("/api/workbook", methods=["GET", "POST"])
def workbook():
    workbook_path, is_temp = workbook_path_from_request()
    try:
        return jsonify(workbook_payload(read_workbook_sheets(workbook_path)))
    finally:
        if is_temp:
            workbook_path.unlink(missing_ok=True)


@app.post("/api/solve")
def solve():
    request_started_at = time.perf_counter()
    lock_acquired = SOLVE_LOCK.acquire(blocking=False)
    if not lock_acquired:
        return jsonify(
            {
                "error": (
                    "Another optimization is already running. Wait for it to finish "
                    "before starting a new run."
                )
            }
        ), 409
    try:
        prepare_started_at = time.perf_counter()
        updated_sheets, workbook_path, is_temp = prepared_sheets_from_request()
        prepare_seconds = time.perf_counter() - prepare_started_at
        input_fingerprint = workbook_fingerprint(updated_sheets)

        model_started_at = time.perf_counter()
        tables, metrics, prepared_path = solve_prepared_sheets(updated_sheets)
        model_seconds = time.perf_counter() - model_started_at

        response_started_at = time.perf_counter()
        payload = build_response(tables, metrics, updated_sheets)
        payload["runId"] = cache_solved_run(tables, metrics, updated_sheets)
        response_seconds = time.perf_counter() - response_started_at
        request_seconds = time.perf_counter() - request_started_at
        payload["diagnostics"] = {
            "scenario": request.form.get("scenario", "unknown"),
            "inputFingerprint": input_fingerprint,
            "prepareSeconds": prepare_seconds,
            "modelCallSeconds": model_seconds,
            "responseSeconds": response_seconds,
            "requestSeconds": request_seconds,
        }
        app.logger.info(
            "solve_complete scenario=%s input=%s prepare=%.3fs model=%.3fs "
            "response=%.3fs request=%.3fs hierarchy=%.3fs stages=[%.3f, %.3f, %.3f, %.3f]",
            payload["diagnostics"]["scenario"],
            input_fingerprint,
            prepare_seconds,
            model_seconds,
            response_seconds,
            request_seconds,
            payload["kpis"]["solveSeconds"],
            payload["kpis"]["stage1Seconds"],
            payload["kpis"]["stage2Seconds"],
            payload["kpis"]["stage3Seconds"],
            payload["kpis"]["stage4Seconds"],
        )
        return jsonify(payload)
    except Exception as exc:  # pragma: no cover - surfaced to browser for local app use
        return jsonify({"error": str(exc)}), 500
    finally:
        if "is_temp" in locals() and is_temp:
            workbook_path.unlink(missing_ok=True)
        if "prepared_path" in locals():
            prepared_path.unlink(missing_ok=True)
        SOLVE_LOCK.release()


@app.post("/api/export-excel")
def export_excel():
    try:
        request_data = request.get_json(silent=True) or request.form
        run_id = str(request_data.get("runId", "")).strip()
        run = cached_run(run_id)
        if run is None:
            return jsonify(
                {"error": "This solved run is no longer cached. Run optimization again before exporting."}
            ), 410
        if run["excel"] is None:
            with NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp:
                export_path = Path(tmp.name)
            try:
                write_excel_solution(
                    str(export_path),
                    export_tables_for_run(run["tables"], run["metrics"], run["sheets"]),
                )
                run["excel"] = export_path.read_bytes()
            finally:
                export_path.unlink(missing_ok=True)
        return send_file(
            BytesIO(run["excel"]),
            as_attachment=True,
            download_name="smartfactory_results.xlsx",
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    except Exception as exc:  # pragma: no cover - surfaced to browser for local app use
        return jsonify({"error": str(exc)}), 500


if __name__ == "__main__":
    server_lock = acquire_server_instance_lock(5000)
    try:
        app.run(
            debug=False,
            use_reloader=False,
            threaded=True,
            host="127.0.0.1",
            port=5000,
        )
    finally:
        server_lock.close()
