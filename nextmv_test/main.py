# %%
from pathlib import Path
import argparse
import time
import pandas as pd
import pyomo.environ as pyo
import numpy as np
import json

# %%

PROGRESS_COLUMNS = [
    "OrderID",
    "Client",
    "Product",
    "CurrentStage",
    "Quantity",
    "ExpectedAvailablePeriod",
    "CashAlreadyPaid",
    "Notes",
]


DEFAULT_UPFRONT_CASH_PCT = {
    "Advance": 0.50,
    "Good": 0.30,
    "Bad": 0.10,
}

DEFAULT_COMPLETION_CASH_PCT = {
    "Advance": 0.50,
    "Good": 0.60,
    "Bad": 0.60,
}

DEFAULT_DELAYED_CASH_PCT = {
    "Advance": 0.00,
    "Good": 0.10,
    "Bad": 0.30,
}

# A delivery week is a shared dispatch event across all orders. Individual
# orders may contribute any positive quantity, but their combined planned
# delivery must meet this threshold. If total remaining demand is smaller, the
# final effective threshold is reduced to that remaining quantity.
DEFAULT_MINIMUM_OVERALL_DELIVERY_QUANTITY = 500.0
DEFAULT_INDIVIDUAL_DELIVERY_FRACTION_OF_MEDIAN = 0.25

# Quantities represent garment units. Before completion, at least one unit must
# remain undelivered; this gives the cumulative completion binary a strong link.
MIN_UNFINISHED_QUANTITY = 1.0

# Objective values passed between lexicographic stages need a slightly wider
# allowance than physical constraints to avoid false MIP infeasibility at a
# solver feasibility boundary. This is far below one operational week.
LEXICOGRAPHIC_TOLERANCE = 1e-4


def read_optional_sheet(file_path: Path, sheet_name: str, columns: list[str]) -> pd.DataFrame:
    try:
        return pd.read_excel(file_path, sheet_name=sheet_name)
    except ValueError:
        return pd.DataFrame(columns=columns)


def normalize_stage(value) -> str:
    return str(value or "").strip().lower().replace("_", " ").replace("-", " ")


def operational_delay_weeks(delivery_week, due_week, grace_weeks) -> float:
    """Return user-facing delay after grace, independent of solver tolerance."""
    return max(
        0.0,
        float(delivery_week) - float(due_week) - float(grace_weeks),
    )


def ensure_order_ids(df: pd.DataFrame) -> pd.DataFrame:
    updated = df.copy()
    if "OrderID" not in updated.columns:
        counts = updated.groupby(["Client", "Product"], dropna=False).cumcount() + 1
        base = updated["Client"].astype(str) + "-" + updated["Product"].astype(str)
        duplicated = updated.duplicated(["Client", "Product"], keep=False)
        updated.insert(0, "OrderID", base.where(~duplicated, base + "-" + counts.astype(str)))
    updated["OrderID"] = updated["OrderID"].fillna("").astype(str)
    missing = updated["OrderID"].str.strip() == ""
    if missing.any():
        counts = updated.groupby(["Client", "Product"], dropna=False).cumcount() + 1
        updated.loc[missing, "OrderID"] = (
            updated.loc[missing, "Client"].astype(str)
            + "-"
            + updated.loc[missing, "Product"].astype(str)
            + "-"
            + counts.loc[missing].astype(str)
        )
    if updated["OrderID"].duplicated().any():
        duplicates = updated.loc[updated["OrderID"].duplicated(keep=False), "OrderID"].tolist()
        raise ValueError(f"OrderID must be unique. Duplicate OrderID values: {duplicates}")
    return updated


def percent_from_clients_products(df: pd.DataFrame, column: str, default: float) -> float:
    if column not in df.columns:
        return default
    value = pd.to_numeric(df[column], errors="coerce").dropna()
    return float(value.iloc[0]) if not value.empty else default


def numeric_from_clients_products(df: pd.DataFrame, column: str, default: float) -> float:
    if column not in df.columns:
        return default
    value = pd.to_numeric(df[column], errors="coerce").dropna()
    return float(value.iloc[0]) if not value.empty else default


def cash_parameter_value(
    cash_df: pd.DataFrame,
    names: str | tuple[str, ...],
    default: float | None = None,
) -> float | None:
    """Read a named value from a Parameter/Value Cash sheet."""
    if not {"Parameter", "Value"}.issubset(cash_df.columns):
        return default
    accepted = {str(name).strip().lower() for name in ((names,) if isinstance(names, str) else names)}
    parameters = cash_df["Parameter"].fillna("").astype(str).str.strip().str.lower()
    values = pd.to_numeric(cash_df.loc[parameters.isin(accepted), "Value"], errors="coerce").dropna()
    return float(values.iloc[0]) if not values.empty else default


def client_category(client: str, advance_clients: list, good_clients: list) -> str:
    if client in advance_clients:
        return "Advance"
    if client in good_clients:
        return "Good"
    return "Bad"


def load_excel_data(file_path: Path):
    df=pd.read_excel(file_path,sheet_name="Orders")
    df=ensure_order_ids(df)
    df1=pd.read_excel(file_path,sheet_name="PantGroups")
    df2=pd.read_excel(file_path,sheet_name="PaymentDelay")
    df3=pd.read_excel(file_path,sheet_name="ProductParams")
    df4=pd.read_excel(file_path,sheet_name="PendingCash")
    df5=pd.read_excel(file_path,sheet_name="Cash")
    df6=pd.read_excel(file_path,sheet_name="ValueTable")
    df7=pd.read_excel(file_path,sheet_name="Clients-Products")
    df8=read_optional_sheet(file_path, "OrderProgress", PROGRESS_COLUMNS)
    # clients = ["A", "B", "C", "D", "E", "F", "G"]
    # products = ["shirt", "shorts", "pants", "blazer", "track_tshirt", "track_pants"]
    clients = df7["Clients"].dropna().to_list()
    products = df7["Products"].dropna().to_list()
    Advance_clients = df7["Advance Clients"].dropna().to_list()
    Good_clients= df7["Good Clients"].dropna().to_list()
    Bad_clients= df7["Bad Clients"].dropna().to_list()
    orders = df.set_index("OrderID")[["Client", "Product", "Demand", "Value", "OrderDay", "Due", "Grace"]].to_dict(orient="index")
    due_grace = (
        pd.to_numeric(df["Due"], errors="coerce")
        + pd.to_numeric(df["Grace"], errors="coerce").fillna(0)
    ).dropna()
    progress_periods = pd.to_numeric(df8.get("ExpectedAvailablePeriod", pd.Series(dtype=float)), errors="coerce").dropna()
    horizon_candidates = [int(due_grace.max()) if not due_grace.empty else 32]
    if not progress_periods.empty:
        horizon_candidates.append(int(progress_periods.max()))
    required_horizon = max(horizon_candidates)
    configured_horizon_value = cash_parameter_value(
        df5,
        ("TimeHorizon", "PlanningHorizon", "Horizon", "T"),
    )
    if configured_horizon_value is None:
        horizon = required_horizon
    else:
        if configured_horizon_value <= 0 or not float(configured_horizon_value).is_integer():
            raise ValueError("Cash parameter TimeHorizon must be a positive whole number of weeks.")
        horizon = int(configured_horizon_value)
        if horizon < required_horizon:
            raise ValueError(
                f"TimeHorizon is {horizon} weeks, but Due + Grace or current progress "
                f"requires at least {required_horizon} weeks. Use TimeHorizon >= {required_horizon}."
            )
    periods = list(range(1, horizon + 1))
    Client_product={i: [order_id for order_id, order in orders.items() if order["Client"] == i] for i in clients}
    payment_delay=df2.set_index("Client")["PaymentDelay"].to_dict()
    Pantgroups=df1.set_index("Client")["PantGroup"].to_dict()
    Pant_groups=df1["PantGroup"].unique().tolist()
    Clientgroups={g:[i for i in Pantgroups if Pantgroups[i]==g] for g in Pant_groups}
    group_pants_pairs = {
        g: [order_id for order_id, order in orders.items() if order["Product"] == "pants" and order["Client"] in Clientgroups[g]]
        for g in Pant_groups
    }
    ij=[order_id for order_id in orders.keys()]
    ipants=[order_id for order_id, order in orders.items() if order["Product"]=="pants"]
    inonpants=[order_id for order_id, order in orders.items() if order["Product"]!="pants"]
    raw_material_lead=df3.set_index("Product")["RMLead"].to_dict()
    raw_material_cost=df3.set_index("Product")["RMCost"].to_dict()
    contract_cost=df3.set_index("Product")["ContractCost"].to_dict()
    contract_time=df3.set_index("Product")["PipeTime"].to_dict()
    del_time=df3.set_index("Product")["DeliveryTime"].to_dict()
    pending_cash=df4.set_index(["Client","Period"])["PendCash"].to_dict()
    pending_cashschedule = {(i, t): pending_cash.get((i, t), 0.0) for i in clients for t in periods}
    base_cash_values = pd.to_numeric(df7.get("base_cash", pd.Series(dtype=float)), errors="coerce").dropna()
    client_products_base_cash = float(base_cash_values.iloc[0]) if not base_cash_values.empty else None
    base_cash = cash_parameter_value(df5, "Cash0", client_products_base_cash)
    if base_cash is None:
        raise ValueError(
            "Opening cash is missing. Add Cash0 to the Cash Parameter/Value sheet "
            "or base_cash to Clients-Products."
        )
    if base_cash < 0:
        raise ValueError("Opening cash must be nonnegative.")
    advance_upfront_pct = percent_from_clients_products(df7, "AdvanceCashPct", DEFAULT_UPFRONT_CASH_PCT["Advance"])
    good_upfront_pct = percent_from_clients_products(df7, "GoodCashPct", DEFAULT_UPFRONT_CASH_PCT["Good"])
    bad_upfront_pct = percent_from_clients_products(df7, "BadCashPct", DEFAULT_UPFRONT_CASH_PCT["Bad"])
    advance_cash=advance_upfront_pct*sum(order["Value"] for order in orders.values() if order["Client"] in Advance_clients)
    good_cash=good_upfront_pct*sum(order["Value"] for order in orders.values() if order["Client"] in Good_clients)
    bad_cash=bad_upfront_pct*sum(order["Value"] for order in orders.values() if order["Client"] in Bad_clients)
    Cash_0=base_cash+advance_cash+good_cash+bad_cash
    upfront_pct_by_category = {
        "Advance": advance_upfront_pct,
        "Good": good_upfront_pct,
        "Bad": bad_upfront_pct,
    }
    immediate_completion_pct = {
        category: percent_from_clients_products(
            df7,
            f"{category}CompletionCashPct",
            DEFAULT_COMPLETION_CASH_PCT[category],
        )
        for category in DEFAULT_COMPLETION_CASH_PCT
    }
    delayed_completion_pct = {
        category: percent_from_clients_products(
            df7,
            f"{category}DelayedCashPct",
            DEFAULT_DELAYED_CASH_PCT[category],
        )
        for category in DEFAULT_DELAYED_CASH_PCT
    }
    for category in upfront_pct_by_category:
        total_pct = (
            upfront_pct_by_category[category]
            + immediate_completion_pct[category]
            + delayed_completion_pct[category]
        )
        if abs(total_pct - 1.0) > 1e-9:
            raise ValueError(
                f"{category} cash percentages must total 1.0; received {total_pct:.6f}."
            )

    Immediate_value_table = {}
    Delayed_value_table = {}
    Value_table = {}
    for order_id, order in orders.items():
        client = order["Client"]
        category = client_category(client, Advance_clients, Good_clients)
        order_value = float(order["Value"])
        Immediate_value_table[order_id] = order_value * immediate_completion_pct[category]
        Delayed_value_table[order_id] = order_value * delayed_completion_pct[category]
        Value_table[order_id] = Immediate_value_table[order_id] + Delayed_value_table[order_id]
    priority_weight = {
        i: 3.0 if i in Advance_clients else 2.0 if i in Good_clients else 1.0
        for i in clients
    }
    fixed_rm_arrival = {(order_id, t): 0.0 for order_id in orders.keys() for t in periods}
    fixed_production_ready = {(order_id, t): 0.0 for order_id in orders.keys() for t in periods}
    fixed_delivery = {(order_id, t): 0.0 for order_id in orders.keys() for t in periods}
    already_delivered = {order_id: 0.0 for order_id in orders.keys()}
    progress_raw_covered = {order_id: 0.0 for order_id in orders.keys()}
    progress_stage_total = {order_id: 0.0 for order_id in orders.keys()}
    initial_inventory_nonpants = {order_id: 0.0 for order_id in inonpants}
    initial_inventory_pants = {g: 0.0 for g in Pant_groups}

    for _, row in df8.iterrows():
        order_id = str(row.get("OrderID", "")).strip()
        if not order_id:
            matches = df[
                (df["Client"].astype(str) == str(row.get("Client")))
                & (df["Product"].astype(str) == str(row.get("Product")))
            ]["OrderID"].tolist()
            if len(matches) != 1:
                raise ValueError(
                    "OrderProgress rows must include OrderID when Client/Product is not unique."
                )
            order_id = str(matches[0])
        if order_id not in orders:
            continue
        i = orders[order_id]["Client"]
        j = orders[order_id]["Product"]
        qty = pd.to_numeric(pd.Series([row.get("Quantity")]), errors="coerce").fillna(0.0).iloc[0]
        if qty <= 0:
            continue
        qty = float(qty)
        progress_stage_total[order_id] += qty
        if progress_stage_total[order_id] > float(orders[order_id]["Demand"]) + 1e-6:
            raise ValueError(
                f"OrderProgress quantity exceeds demand for OrderID {order_id}. "
                f"Progress={progress_stage_total[order_id]}, Demand={orders[order_id]['Demand']}."
            )
        stage = normalize_stage(row.get("CurrentStage"))
        period_value = pd.to_numeric(pd.Series([row.get("ExpectedAvailablePeriod")]), errors="coerce").iloc[0]
        period = int(period_value) if pd.notna(period_value) else 1
        period = min(max(period, 1), max(periods))

        if stage in {"raw material ordered", "material ordered", "rm ordered"}:
            fixed_rm_arrival[(order_id, period)] += qty
            progress_raw_covered[order_id] += qty
        elif stage in {"raw material available", "material available", "rm available"}:
            if j == "pants":
                initial_inventory_pants[Pantgroups[i]] += qty
            else:
                initial_inventory_nonpants[order_id] += qty
            progress_raw_covered[order_id] += qty
        elif stage in {"in production", "production in progress"}:
            fixed_production_ready[(order_id, period)] += qty
            progress_raw_covered[order_id] += qty
        elif stage in {"production ready", "production complete", "awaiting delivery"}:
            fixed_production_ready[(order_id, 1)] += qty
            progress_raw_covered[order_id] += qty
        elif stage in {"dispatched", "dispatch", "in delivery", "awaiting customer delivery"}:
            fixed_production_ready[(order_id, 1)] += qty
            fixed_delivery[(order_id, period)] += qty
            progress_raw_covered[order_id] += qty
        elif stage in {"delivered", "customer delivery complete", "complete"}:
            already_delivered[order_id] += qty
            progress_raw_covered[order_id] += qty

    remaining_raw_order_qty = {
        order_id: max(0.0, float(orders[order_id]["Demand"]) - progress_raw_covered[order_id])
        for order_id in orders.keys()
    }
    remaining_delivery_qty = {
        order_id: max(
            0.0,
            float(orders[order_id]["Demand"])
            - already_delivered[order_id]
            - sum(fixed_delivery[(order_id, t)] for t in periods),
        )
        for order_id in orders.keys()
    }
    configured_minimum_delivery_qty = numeric_from_clients_products(
        df7,
        "MinimumOverallDeliveryQty",
        DEFAULT_MINIMUM_OVERALL_DELIVERY_QUANTITY,
    )
    if configured_minimum_delivery_qty < 0:
        raise ValueError("MinimumOverallDeliveryQty must be nonnegative.")
    total_remaining_delivery_qty = sum(remaining_delivery_qty.values())
    minimum_overall_delivery_qty = min(
        configured_minimum_delivery_qty,
        total_remaining_delivery_qty,
    )
    positive_demands = [
        float(order["Demand"])
        for order in orders.values()
        if float(order["Demand"]) > 0
    ]
    data_driven_individual_minimum = (
        min(
            min(positive_demands),
            float(np.median(positive_demands))
            * DEFAULT_INDIVIDUAL_DELIVERY_FRACTION_OF_MEDIAN,
        )
        if positive_demands
        else 0.0
    )
    configured_individual_delivery_qty = numeric_from_clients_products(
        df7,
        "MinimumIndividualDeliveryQty",
        data_driven_individual_minimum,
    )
    if configured_individual_delivery_qty < 0:
        raise ValueError("MinimumIndividualDeliveryQty must be nonnegative.")
    minimum_individual_delivery_qty = {
        order_id: min(
            configured_individual_delivery_qty,
            remaining_delivery_qty[order_id],
        )
        for order_id in orders.keys()
    }
    y_requires_planned_delivery = {
        order_id: (
            remaining_delivery_qty[order_id] > 1e-9
            and already_delivered[order_id] <= 1e-9
            and sum(fixed_delivery[(order_id, t)] for t in periods) <= 1e-9
        )
        for order_id in orders.keys()
    }
    completion_gap_qty = {
        order_id: (
            minimum_individual_delivery_qty[order_id]
            if y_requires_planned_delivery[order_id]
            else min(
                MIN_UNFINISHED_QUANTITY,
                max(0.0, float(orders[order_id]["Demand"])),
            )
        )
        for order_id in orders.keys()
    }
    group_has_progress = {
        group: any(progress_stage_total[order_id] > 1e-9 for order_id in pairs)
        for group, pairs in group_pants_pairs.items()
    }
    earliest_y = {}
    for order_id, order in orders.items():
        product = order["Product"]
        if product == "pants":
            group = Pantgroups[order["Client"]]
            group_orders = group_pants_pairs[group]
            if group_has_progress[group] or not group_orders:
                earliest = 1
            else:
                earliest = (
                    min(int(orders[group_order]["OrderDay"]) for group_order in group_orders)
                    + int(raw_material_lead[product])
                    + int(contract_time[product])
                )
        elif progress_stage_total[order_id] > 1e-9:
            # Progress-stage-specific windows will be added separately. Week 1
            # is conservative and cannot remove a feasible progress schedule.
            earliest = 1
        else:
            earliest = (
                int(order["OrderDay"])
                + int(raw_material_lead[product])
                + int(contract_time[product])
            )
        earliest_y[order_id] = max(1, earliest)

    data={
        "periods": periods,
        "configured_horizon": horizon,
        "required_horizon": required_horizon,
        "base_cash": base_cash,
        "clients": clients,
        "products": products,
        "Advance_clients": Advance_clients,
        "Good_clients": Good_clients,
        "Bad_clients": Bad_clients,
        "orders": orders,
        "Client_product": Client_product,
        "payment_delay": payment_delay,
        "Pantgroups": Pantgroups,
        "Pant_groups": Pant_groups,
        "Clientgroups": Clientgroups,
        "group_pants_pairs": group_pants_pairs,
        "ij": ij,
        "ipants": ipants,
        "inonpants": inonpants,
        "raw_material_lead": raw_material_lead,
        "raw_material_cost": raw_material_cost,
        "contract_cost": contract_cost,
        "contract_time": contract_time,
        "del_time": del_time,
        "pending_cashschedule": pending_cashschedule,
        "Cash_0": Cash_0,
        "Value_table": Value_table,
        "Immediate_value_table": Immediate_value_table,
        "Delayed_value_table": Delayed_value_table,
        "upfront_pct_by_category": upfront_pct_by_category,
        "immediate_completion_pct": immediate_completion_pct,
        "delayed_completion_pct": delayed_completion_pct,
        "priority_weight": priority_weight,
        "initial_inventory_nonpants": initial_inventory_nonpants,
        "initial_inventory_pants": initial_inventory_pants,
        "fixed_rm_arrival": fixed_rm_arrival,
        "fixed_production_ready": fixed_production_ready,
        "fixed_delivery": fixed_delivery,
        "already_delivered": already_delivered,
        "remaining_raw_order_qty": remaining_raw_order_qty,
        "remaining_delivery_qty": remaining_delivery_qty,
        "configured_minimum_delivery_qty": configured_minimum_delivery_qty,
        "minimum_overall_delivery_qty": minimum_overall_delivery_qty,
        "data_driven_individual_minimum": data_driven_individual_minimum,
        "configured_individual_delivery_qty": configured_individual_delivery_qty,
        "minimum_individual_delivery_qty": minimum_individual_delivery_qty,
        "y_requires_planned_delivery": y_requires_planned_delivery,
        "completion_gap_qty": completion_gap_qty,
        "earliest_y": earliest_y,
    }
    return data

# %%
def build_model(
    data,
    late_binary: bool = True,
    enable_borrowing: bool = False,
):
    model=pyo.ConcreteModel("School Textile Company")
    model.t = pyo.Set(initialize=data["periods"], ordered=True)
    model.cl = pyo.Set(initialize=data["clients"])
    model.pr = pyo.Set(initialize=data["products"])
    model.Advance_clients = pyo.Set(initialize=data["Advance_clients"])
    model.Good_clients = pyo.Set(initialize=data["Good_clients"])
    model.Bad_clients = pyo.Set(initialize=data["Bad_clients"])
    model.orders = data["orders"]
    model.Client_product = data["Client_product"]
    model.payment_delay = data["payment_delay"]
    model.Pantgroups = data["Pantgroups"]
    model.pg = pyo.Set(initialize=data["Pant_groups"])
    model.grp_pairs= data["group_pants_pairs"]
    model.Clientgroups = data["Clientgroups"]
    model.ij = pyo.Set(initialize=data["ij"])
    model.ipants = pyo.Set(initialize=data["ipants"])
    model.inonpants = pyo.Set(initialize=data["inonpants"])
    model.rm_lead = data["raw_material_lead"]
    model.rm_cost = data["raw_material_cost"]
    model.contr_cost = data["contract_cost"]
    model.contr_time = data["contract_time"]
    model.del_time = data["del_time"]
    model.pending_cashschedule = data["pending_cashschedule"]
    model.Cash_0 = data["Cash_0"]
    model.Value_table = data["Value_table"]
    model.Immediate_value_table = data["Immediate_value_table"]
    model.Delayed_value_table = data["Delayed_value_table"]
    model.priority_weight = data.get("priority_weight", {i: 1.0 for i in data["clients"]})
    model.initial_inventory_nonpants = data["initial_inventory_nonpants"]
    model.initial_inventory_pants = data["initial_inventory_pants"]
    model.fixed_rm_arrival = data["fixed_rm_arrival"]
    model.fixed_production_ready = data["fixed_production_ready"]
    model.fixed_delivery = data["fixed_delivery"]
    model.already_delivered = data["already_delivered"]
    model.remaining_raw_order_qty = data["remaining_raw_order_qty"]
    model.remaining_delivery_qty = data["remaining_delivery_qty"]
    model.minimum_overall_delivery_qty = data["minimum_overall_delivery_qty"]
    model.minimum_individual_delivery_qty = data[
        "minimum_individual_delivery_qty"
    ]
    model.y_requires_planned_delivery = data["y_requires_planned_delivery"]
    model.completion_gap_qty = data["completion_gap_qty"]
    model.earliest_y = data["earliest_y"]

    model.O=pyo.Var(model.ij, model.t, domain=pyo.NonNegativeReals)
    model.X=pyo.Var(model.ij, model.t, domain=pyo.NonNegativeReals)
    model.Y=pyo.Var(model.ij, model.t, domain=pyo.Binary)
    model.Deli=pyo.Var(model.ij, model.t, domain=pyo.NonNegativeReals)
    model.Ship=pyo.Var(model.t, domain=pyo.Binary)
    model.Deliver=pyo.Var(model.ij, model.t, domain=pyo.Binary)
    model.Invnp=pyo.Var(model.inonpants, model.t, domain=pyo.NonNegativeReals)
    model.Cash=pyo.Var(model.t, domain=pyo.NonNegativeReals)
    model.Ocash=pyo.Var(model.cl, model.t, domain=pyo.NonNegativeReals)
    model.FutureReceipts=pyo.Var(model.cl, model.t, domain=pyo.NonNegativeReals)
    if enable_borrowing:
        model.Borrowing=pyo.Var(model.t, domain=pyo.NonNegativeReals)
    model.Invp=pyo.Var(model.pg, model.t, domain=pyo.NonNegativeReals)
    model.lambd=pyo.Var(model.ij, domain=pyo.NonNegativeReals)
    model.Late=pyo.Var(model.ij, domain=pyo.Binary if late_binary else pyo.UnitInterval)

    for order_id in model.ij:
        for t in model.t:
            if t < model.earliest_y[order_id]:
                model.Y[order_id, t].fix(0)


    model.order_condition=pyo.Constraint(
        model.ij, model.t,
        rule=lambda model, order_id, t: (
            model.O[order_id,t]==0 if t<model.orders[order_id]["OrderDay"] else
            pyo.Constraint.Skip
        ),
    )


    model.invnonpants=pyo.Constraint(
        model.inonpants, model.t,
        rule=lambda model, order_id, t: (
            model.Invnp[order_id,t]==(model.initial_inventory_nonpants[order_id] if t==1
                                 else model.Invnp[order_id,t-1])
            + model.fixed_rm_arrival[order_id, t]
            + (model.O[order_id,t-model.rm_lead[model.orders[order_id]["Product"]]] if (t-model.rm_lead[model.orders[order_id]["Product"]])>=1 else 0.0)
            -model.X[order_id,t]
        ),
    )

    model.invpants=pyo.Constraint(
        model.pg, model.t,
        rule=lambda model, g, t: (
            model.Invp[g,t]==(model.initial_inventory_pants[g] if t==1 else model.Invp[g,t-1])
            + sum(model.fixed_rm_arrival[order_id, t] for order_id in model.grp_pairs[g])
            +sum(model.O[order_id,t-model.rm_lead[model.orders[order_id]["Product"]]] if (t-model.rm_lead[model.orders[order_id]["Product"]])>=1 else 0.0
                 for order_id in model.grp_pairs[g])
            -sum(model.X[order_id,t] for order_id in model.grp_pairs[g])
        ),
    )

    model.orderlimit=pyo.Constraint(
        model.ij,
        rule=lambda model, order_id: (
            sum(model.O[order_id,t] for t in model.t)==model.remaining_raw_order_qty[order_id]
        ),
    )

    # Extra constraint from the notebook version; new2_clean.py only enforces
    # total ordered quantity and total delivered/ready quantity against demand.
    # model.productionlimit=pyo.Constraint(
    #     model.ij,
    #     rule=lambda model, i, j: (
    #         sum(model.X[i,j,t] for t in model.t)==model.orders[i,j]["Demand"]
    #     ),
    # )

    model.production_delivery_linkage=pyo.Constraint(
        model.ij, model.t,
        rule=lambda model, order_id, t: (
            sum(model.X[order_id,tau] for tau in model.t if tau<=(t-model.contr_time[model.orders[order_id]["Product"]]))
            + sum(model.fixed_production_ready[order_id, tau] for tau in model.t if tau<=t)
            >=sum(model.Deli[order_id,tau] for tau in model.t if tau<=t)
            + sum(model.fixed_delivery[order_id, tau] for tau in model.t if tau<=t)
        ),
    )

    model.deliverylimit=pyo.Constraint(
        model.ij,
        rule=lambda model, order_id: (
            sum(model.Deli[order_id,t] for t in model.t)==model.remaining_delivery_qty[order_id]
        ),
    )

    total_remaining_delivery_qty = sum(model.remaining_delivery_qty.values())
    model.overall_delivery_minimum=pyo.Constraint(
        model.t,
        rule=lambda model, t: (
            sum(model.Deli[order_id, t] for order_id in model.ij)
            >= model.minimum_overall_delivery_qty * model.Ship[t]
        ),
    )
    model.overall_delivery_activation=pyo.Constraint(
        model.t,
        rule=lambda model, t: (
            sum(model.Deli[order_id, t] for order_id in model.ij)
            <= total_remaining_delivery_qty * model.Ship[t]
        ),
    )

    model.individual_delivery_minimum=pyo.Constraint(
        model.ij, model.t,
        rule=lambda model, order_id, t: (
            model.Deli[order_id, t]
            >= model.minimum_individual_delivery_qty[order_id]
            * model.Deliver[order_id, t]
        ),
    )
    model.individual_delivery_activation=pyo.Constraint(
        model.ij, model.t,
        rule=lambda model, order_id, t: (
            model.Deli[order_id, t]
            <= model.remaining_delivery_qty[order_id]
            * model.Deliver[order_id, t]
        ),
    )
    # Redundant dispatch linkage retained for reference. A positive Deli forces
    # Deliver=1 through individual_delivery_activation, and positive aggregate
    # delivery already forces Ship=1 through overall_delivery_activation.
    # Keeping this block active adds one row per order/week without tightening
    # the integer-feasible set and materially slows HiGHS on the current data.
    # model.individual_delivery_uses_dispatch=pyo.Constraint(
    #     model.ij, model.t,
    #     rule=lambda model, order_id, t: (
    #         model.Deliver[order_id, t] <= model.Ship[t]
    #     ),
    # )
    model.completion_uses_delivery_activity=pyo.Constraint(
        model.ij, model.t,
        rule=lambda model, order_id, t: (
            model.Y[order_id, t] <= model.Deliver[order_id, t]
            if model.y_requires_planned_delivery[order_id]
            else pyo.Constraint.Skip
        ),
    )

    # Previous per-period linkage retained for reference. Like the cumulative
    # >= form below, it allowed Y after delivery had already reached demand.
    # model.delivery_time_linkage=pyo.Constraint(
    #     model.ij, model.t,
    #     rule=lambda model, order_id,t: (
    #         sum(model.Deli[order_id,tau] for tau in model.t if tau<=t)
    #         + sum(model.fixed_delivery[order_id, tau] for tau in model.t if tau<=t)
    #         + model.already_delivered[order_id]
    #         >=(model.orders[order_id]['Demand']*model.Y[order_id,t])
    #     ),
    # )

    # Cumulative Y confirms that full delivery has occurred while still
    # allowing partial deliveries. Without a completion tie-break, Y may be
    # selected after the first week cumulative delivery reaches demand.
    model.cumulative_delivery_completion_linkage=pyo.Constraint(
        model.ij, model.t,
        rule=lambda model, order_id,t: (
            sum(model.Deli[order_id,tau] for tau in model.t if tau<=t)
            + sum(model.fixed_delivery[order_id, tau] for tau in model.t if tau<=t)
            + model.already_delivered[order_id]
            >= model.orders[order_id]['Demand']
            * sum(model.Y[order_id, tau] for tau in model.t if tau<=t)
        ),
    )

    model.cumulative_delivery_before_completion=pyo.Constraint(
        model.ij, model.t,
        rule=lambda model, order_id, t: (
            sum(model.Deli[order_id, tau] for tau in model.t if tau <= t)
            + sum(
                model.fixed_delivery[order_id, tau]
                for tau in model.t
                if tau <= t
            )
            + model.already_delivered[order_id]
            <= model.orders[order_id]["Demand"]
            - model.completion_gap_qty[order_id]
            * (
                1
                - sum(
                    model.Y[order_id, tau]
                    for tau in model.t
                    if tau <= t
                )
            )
        ),
    )

    model.yij_summation=pyo.Constraint(
        model.ij,
        rule=lambda model, order_id: (
            sum(model.Y[order_id,t] for t in model.t)==1
        ),
    )

    model.duedate_linkage=pyo.Constraint(
        model.ij,
        rule=lambda model, order_id: (
            (sum(t*model.Y[order_id,t] for t in model.t) + model.del_time[model.orders[order_id]["Product"]])
            <= (model.orders[order_id]["Due"] + model.orders[order_id]["Grace"] + model.lambd[order_id])
        ),
    )

    delay_threshold = 0.5
    delay_big_m = max(
        1.0,
        max(data["periods"])
        + max(data["del_time"].values())
        - min(order["Due"] + order["Grace"] for order in data["orders"].values())
        + 1.0,
    )
    model.late_link=pyo.Constraint(
        model.ij,
        rule=lambda model, order_id: (
            model.lambd[order_id] <= delay_threshold + delay_big_m * model.Late[order_id]
        ),
    )

    model.cash_flow=pyo.Constraint(
        model.t,
        rule=lambda model, t: (
            model.Cash[t]==sum(model.pending_cashschedule[i,t] for i in model.cl)
            + sum(model.Ocash[i,t] for i in model.cl)
            + sum(model.FutureReceipts[i,t] for i in model.cl)
            + (model.Borrowing[t] if enable_borrowing else 0.0)
            + (model.Cash_0 if t==1 else model.Cash[t-1])
            - sum(model.O[order_id,t]*model.rm_cost[model.orders[order_id]["Product"]] for order_id in model.ij)
            -sum(model.X[order_id,t]*model.contr_cost[model.orders[order_id]["Product"]] for order_id in model.ij)
        ),
    )

    model.cash_feasibility=pyo.Constraint(
        model.t,
        rule=lambda model, t:(
        sum(model.rm_cost[model.orders[order_id]["Product"]]*model.O[order_id,t] for order_id in model.ij)
        + sum(model.contr_cost[model.orders[order_id]["Product"]]*model.X[order_id,t] for order_id in model.ij)
        <= (model.Cash_0 if t==1 else model.Cash[t-1])
        + sum(model.Ocash[i,t] for i in model.cl)
        + sum(model.FutureReceipts[i,t] for i in model.cl)
        + sum(model.pending_cashschedule[i,t] for i in model.cl)
        + (model.Borrowing[t] if enable_borrowing else 0.0)
        ),
    )

    # Completion cash is received when customer delivery completes; no client
    # payment delay applies to this portion.
    model.order_cash_linkage=pyo.Constraint(
        model.cl, model.t,
        rule=lambda model, i, t: (
            model.Ocash[i, t]
            == sum(
                model.Immediate_value_table[order_id]
                * model.Y[
                    order_id,
                    t - model.del_time[model.orders[order_id]["Product"]],
                ]
                for order_id in model.Client_product[i]
                if t - model.del_time[model.orders[order_id]["Product"]] >= 1
            )
        ),
    )

    # The retained balance follows the client's payment delay. Receipts beyond
    # the model horizon are tracked in the Future Receipts report instead.
    model.future_receipts_linkage=pyo.Constraint(
        model.cl, model.t,
        rule=lambda model, i, t: (
            model.FutureReceipts[i, t]
            == sum(
                model.Delayed_value_table[order_id]
                * model.Y[
                    order_id,
                    t
                    - model.del_time[model.orders[order_id]["Product"]]
                    - model.payment_delay[i],
                ]
                for order_id in model.Client_product[i]
                if t
                - model.del_time[model.orders[order_id]["Product"]]
                - model.payment_delay[i]
                >= 1
            )
        ),
    )

    return model


def model_summary(
        data: dict,
        stage_models: dict[str, pyo.ConcreteModel],
        stage_statuses: dict[str, str],
) -> pd.DataFrame:
    periods = data["periods"]
    clients = data["clients"]
    orders = data["orders"]
    ij = data["ij"]
    del_time = data["del_time"]
    payment_delay = data["payment_delay"]
    priority_weight = data.get("priority_weight", {})
    immediate_value_table = data["Immediate_value_table"]
    delayed_value_table = data["Delayed_value_table"]
    pending_cashschedule = data["pending_cashschedule"]
    fixed_rm_arrival = data["fixed_rm_arrival"]
    fixed_production_ready = data["fixed_production_ready"]
    fixed_delivery = data["fixed_delivery"]
    already_delivered = data["already_delivered"]
    remaining_raw_order_qty = data["remaining_raw_order_qty"]
    remaining_delivery_qty = data["remaining_delivery_qty"]
    final_stage = next(reversed(stage_models))
    final_model = stage_models[final_stage]

    summary_df= pd.DataFrame(
        [
            {
                "Stage": stage,
                "Status": stage_statuses[stage],
                "Total Delay": sum(pyo.value(model.lambd[order_id]) for order_id in ij),
                "Completion Time": sum(t*pyo.value(model.Y[order_id, t]) for order_id in ij for t in periods),
                "Priority-Weighted Flow Time": sum(
                    priority_weight.get(orders[order_id]["Client"], 1.0)
                    * (t - orders[order_id]["OrderDay"])
                    * pyo.value(model.Y[order_id, t])
                    for order_id in ij
                    for t in periods
                ),
                "Priority-Weighted Completion Time": sum(
                    priority_weight.get(orders[order_id]["Client"], 1.0)
                    * t
                    * pyo.value(model.Y[order_id, t])
                    for order_id in ij
                    for t in periods
                ),
                "Cash T": pyo.value(model.Cash[max(periods)]),
                "Total Borrowing": (
                    sum(pyo.value(model.Borrowing[t]) for t in periods)
                    if hasattr(model, "Borrowing")
                    else 0.0
                ),
            }
            for stage, model in stage_models.items()
        ]
    )

    order_df= pd.DataFrame(
        [
            {
                "OrderID": order_id,
                "Client": orders[order_id]["Client"],
                "Product": orders[order_id]["Product"],
                "Due": orders[order_id]["Due"],
                "Grace": orders[order_id]["Grace"],
                "Demand": orders[order_id]["Demand"],
                "Remaining Raw Order Qty": remaining_raw_order_qty[order_id],
                "Already Delivered Qty": already_delivered[order_id],
                "Remaining Delivery Qty": remaining_delivery_qty[order_id],
                "Stage1 Delay": pyo.value(stage_models["Stage 1"].lambd[order_id]),
                "Stage2 Delay": pyo.value(stage_models["Stage 2"].lambd[order_id]),
                "Stage1 Completion": sum(t * pyo.value(stage_models["Stage 1"].Y[order_id, t]) for t in periods),
                "Stage2 Completion": sum(t * pyo.value(stage_models["Stage 2"].Y[order_id, t]) for t in periods),
                "Stage1 Delivery": next((t for t in periods if pyo.value(stage_models["Stage 1"].Y[order_id, t]) > 0.5), None) + del_time[orders[order_id]["Product"]],
                "Stage2 Delivery": next((t for t in periods if pyo.value(stage_models["Stage 2"].Y[order_id, t]) > 0.5), None) + del_time[orders[order_id]["Product"]],
            }
            for order_id in ij
        ]
    )
    if not order_df.empty:
        order_df["Stage1 to Stage2 Y Shift"] = (
            order_df["Stage2 Completion"] - order_df["Stage1 Completion"]
        )
        for stage_number in range(3, len(stage_models) + 1):
            stage_name = f"Stage {stage_number}"
            if stage_name not in stage_models:
                continue
            model = stage_models[stage_name]
            order_df[f"Stage{stage_number} Delay"] = [
                pyo.value(model.lambd[order_id]) for order_id in ij
            ]
            order_df[f"Stage{stage_number} Completion"] = [
                sum(t * pyo.value(model.Y[order_id, t]) for t in periods)
                for order_id in ij
            ]
            order_df[f"Stage{stage_number} Delivery"] = [
                next(
                    t
                    for t in periods
                    if pyo.value(model.Y[order_id, t]) > 0.5
                )
                + del_time[orders[order_id]["Product"]]
                for order_id in ij
            ]
            order_df[f"Stage{stage_number - 1} to Stage{stage_number} Y Shift"] = (
                order_df[f"Stage{stage_number} Completion"]
                - order_df[f"Stage{stage_number - 1} Completion"]
            )
        final_stage_number = int(final_stage.split()[-1])
        final_delivery_column = f"Stage{final_stage_number} Delivery"
        operational_delay = order_df.apply(
            lambda row: operational_delay_weeks(
                row[final_delivery_column], row["Due"], row["Grace"]
            ),
            axis=1,
        )
        order_df["Delay (weeks)"] = operational_delay
        order_df["Status"] = operational_delay.apply(
            lambda value: "On Time" if value <= 0 else "Slight Delay" if value <= 1 else "Delayed"
        )

    future_receipts_rows = []
    production_horizon = max(periods)
    for order_id in ij:
        completion_period = next(
            (t for t in periods if pyo.value(final_model.Y[order_id, t]) > 0.5),
            None,
        )
        if completion_period is None:
            continue
        order = orders[order_id]
        delivery_completion = completion_period + del_time[order["Product"]]
        immediate_amount = float(immediate_value_table[order_id])
        if immediate_amount > 1e-9 and delivery_completion > production_horizon:
            future_receipts_rows.append(
                {
                    "OrderID": order_id,
                    "Client": order["Client"],
                    "Product": order["Product"],
                    "Receipt Component": "Immediate completion payment",
                    "Production Completion Week": completion_period,
                    "Delivery Completion Week": delivery_completion,
                    "Payment Delay (weeks)": 0,
                    "Expected Receipt Week": delivery_completion,
                    "Future Receipt Amount": immediate_amount,
                    "Within Production Horizon": False,
                    "Receipt Status": "Outside horizon - future receivable",
                }
            )

        delayed_amount = float(delayed_value_table[order_id])
        if delayed_amount <= 1e-9:
            continue
        expected_receipt = delivery_completion + payment_delay[order["Client"]]
        within_horizon = expected_receipt <= production_horizon
        future_receipts_rows.append(
            {
                "OrderID": order_id,
                "Client": order["Client"],
                "Product": order["Product"],
                "Receipt Component": "Delayed balance payment",
                "Production Completion Week": completion_period,
                "Delivery Completion Week": delivery_completion,
                "Payment Delay (weeks)": payment_delay[order["Client"]],
                "Expected Receipt Week": expected_receipt,
                "Future Receipt Amount": delayed_amount,
                "Within Production Horizon": within_horizon,
                "Receipt Status": (
                    "Scheduled within horizon"
                    if within_horizon
                    else "Outside horizon - future receivable"
                ),
            }
        )
    future_receipts_df = pd.DataFrame(future_receipts_rows)

    flow_df = pd.DataFrame(
        [
            {
                "OrderID": order_id,
                "Client": orders[order_id]["Client"],
                "Product": orders[order_id]["Product"],
                "Period": t,
                "Ordered Quantity": pyo.value(final_model.O[order_id, t]),
                "Fixed RM Arrival": fixed_rm_arrival[order_id, t],
                "Production Quantity": pyo.value(final_model.X[order_id, t]),
                "Fixed Production Ready": fixed_production_ready[order_id, t],
                "Delivered_Quantity": pyo.value(final_model.Deli[order_id, t]),
                "Individual Delivery Active": int(
                    pyo.value(final_model.Deliver[order_id, t]) > 0.5
                ),
                "Minimum Individual Delivery Quantity": data[
                    "minimum_individual_delivery_qty"
                ][order_id],
                "Configured Minimum Individual Delivery Quantity": data[
                    "configured_individual_delivery_qty"
                ],
                "Small Order Minimum Exception": (
                    data["remaining_delivery_qty"][order_id]
                    < data["configured_individual_delivery_qty"]
                ),
                "Fixed Delivered_Quantity": fixed_delivery[order_id, t],
                "Already Delivered Quantity": already_delivered[order_id] if t == 1 else 0.0,
                "Production Completion Day": pyo.value(final_model.Y[order_id, t]),
            }
            for order_id in ij
            for t in periods
        ]
    )


    cash_df = pd.DataFrame(
        [
            {
                "Period": t,
                "Cash": pyo.value(final_model.Cash[t]),
                "PendCash": sum(pending_cashschedule[(i, t)] for i in clients),
                "ImmediateCompletionCash": sum(
                    pyo.value(final_model.Ocash[i, t]) for i in clients
                ),
                "FutureReceipts": sum(
                    pyo.value(final_model.FutureReceipts[i, t]) for i in clients
                ),
                "Borrowing": (
                    pyo.value(final_model.Borrowing[t])
                    if hasattr(final_model, "Borrowing")
                    else 0.0
                ),
            }
            for t in periods
        ]
    )
    cash_df["OrderCash"] = (
        cash_df["ImmediateCompletionCash"] + cash_df["FutureReceipts"]
    )
    cash_df["Cumulative Borrowing"] = cash_df["Borrowing"].cumsum()

    borrowing_df = cash_df[
        ["Period", "Borrowing", "Cumulative Borrowing"]
    ].copy()

    stage_delivery_df = pd.DataFrame(
        [
            {
                "Stage": stage,
                "Period": t,
                "Dispatch Active": int(pyo.value(model.Ship[t]) > 0.5),
                "Planned Delivery Quantity": sum(
                    pyo.value(model.Deli[order_id, t]) for order_id in ij
                ),
                "Fixed Delivery Quantity": sum(
                    fixed_delivery[order_id, t] for order_id in ij
                ),
                "Minimum Overall Planned Delivery": data[
                    "minimum_overall_delivery_qty"
                ],
            }
            for stage, model in stage_models.items()
            for t in periods
        ]
    )

    sensitivity_df = build_sensitivity_report_df()


    return {
        "Summary": summary_df,
        "Orders Summary": order_df,
        "Flow Summary": flow_df,
        "Cash Summary": cash_df,
        "Borrowing Summary": borrowing_df,
        "Stage Delivery Summary": stage_delivery_df,
        "Future Receipts": future_receipts_df,
        "Sensitivity Report": sensitivity_df
    }


def excel_sheet_name(name: str, used: set[str]) -> str:
    safe = "".join(char if char not in r'[]:*?/\\' else "_" for char in str(name))[:31] or "Sheet"
    candidate = safe
    suffix = 1
    while candidate in used:
        suffix_text = f"_{suffix}"
        candidate = f"{safe[:31 - len(suffix_text)]}{suffix_text}"
        suffix += 1
    used.add(candidate)
    return candidate


def write_excel_solution(file_path: str, tables: dict):
    with pd.ExcelWriter(file_path, engine="openpyxl") as writer:
        used: set[str] = set()
        preferred = {
            "Run Overview": "Run_Overview",
            "Current Progress": "Current_Progress",
            "Summary": "Summary",
            "Orders Summary": "Order_Summary",
            "Flow Summary": "Flow_Summary",
            "Cash Summary": "Cash_Summary",
            "Borrowing Summary": "Borrowing_Summary",
            "Stage Delivery Summary": "Stage_Delivery_Summary",
            "Future Receipts": "Future_Receipts",
            "Sensitivity Report": "Sensitivity_Report",
        }
        for key, sheet_name in preferred.items():
            if key in tables:
                tables[key].to_excel(writer, sheet_name=excel_sheet_name(sheet_name, used), index=False)
        for key, table in tables.items():
            if key in preferred:
                continue
            if isinstance(table, pd.DataFrame):
                table.to_excel(writer, sheet_name=excel_sheet_name(key, used), index=False)


def solve_two_stage(
    data: dict,
    solver_name: str = "appsi_highs",
    solver_time_limit: float | None = None,
    relaxation_time_limit: float | None = 30.0,
    solver_mip_rel_gap: float = 0.005,
    verbose: bool = False,
    include_cash_stage: bool = False,
    stage3_warm_start: bool = False,
    enable_borrowing: bool = False,
    allow_borrowing_fallback: bool = True,
) -> tuple[dict, dict]:
    solve_started_at = time.perf_counter()
    periods = data["periods"]
    ij = data["ij"]
    priority_weight = data.get("priority_weight", {})
    solver = pyo.SolverFactory(solver_name)
    if solver_time_limit:
        solver.options["time_limit"] = float(solver_time_limit)
    solver.options["mip_rel_gap"] = float(solver_mip_rel_gap)

    def is_no_feasible_solution_error(error: Exception) -> bool:
        message = str(error).lower()
        return (
            "feasible solution was not found" in message
            or "no feasible solution" in message
            or "infeasible" in message
        )

    def result_bounds(results):
        def finite_float(value):
            try:
                numeric = float(value)
            except (TypeError, ValueError):
                return None
            return numeric if np.isfinite(numeric) else None

        lower_bound = finite_float(results.problem.lower_bound)
        upper_bound = finite_float(results.problem.upper_bound)
        relative_gap = None
        if lower_bound is not None and upper_bound is not None:
            sense = str(results.problem.sense).lower()
            incumbent = lower_bound if "maximize" in sense else upper_bound
            relative_gap = abs(upper_bound - lower_bound) / max(abs(incumbent), 1.0)
        return lower_bound, upper_bound, relative_gap

    def report_result(stage_name, results):
        lower_bound, upper_bound, relative_gap = result_bounds(results)
        if verbose:
            gap_text = "not available" if relative_gap is None else f"{relative_gap:.4%}"
            print(
                f"{stage_name} bounds: lower={lower_bound}, upper={upper_bound}, "
                f"relative gap={gap_text}",
                flush=True,
            )
        return lower_bound, upper_bound, relative_gap

    def weighted_delay(model):
        return sum(priority_weight.get(data["orders"][order_id]["Client"], 1.0) * model.lambd[order_id] for order_id in ij)

    def weighted_late(model):
        return sum(priority_weight.get(data["orders"][order_id]["Client"], 1.0) * model.Late[order_id] for order_id in ij)

    def completion_sum(model):
        return sum(
            t * model.Y[order_id, t]
            for order_id in ij
            for t in periods
        )

    def priority_weighted_flow_time(model):
        return sum(
            priority_weight.get(data["orders"][order_id]["Client"], 1.0)
            * (t - data["orders"][order_id]["OrderDay"])
            * model.Y[order_id, t]
            for order_id in ij
            for t in periods
        )

    def priority_weighted_completion_time(model):
        return sum(
            priority_weight.get(data["orders"][order_id]["Client"], 1.0)
            * t
            * model.Y[order_id, t]
            for order_id in ij
            for t in periods
        )

    if verbose:
        print(f"Loaded model data: {len(ij)} orders, {len(periods)} weeks.", flush=True)
        print("Starting Stage 1: minimize weighted delay...", flush=True)
    stage1_model = build_model(
        data,
        late_binary=False,
        enable_borrowing=enable_borrowing,
    )
    stage1_model.objective = pyo.Objective(
        expr=weighted_delay(stage1_model),
        sense=pyo.minimize,
    )
    stage1_started_at = time.perf_counter()
    if (
        include_cash_stage
        and allow_borrowing_fallback
        and not enable_borrowing
        and relaxation_time_limit
    ):
        solver.options["time_limit"] = float(relaxation_time_limit)
    try:
        stage1_results = solver.solve(stage1_model)
    except (RuntimeError, ValueError) as error:
        stage1_elapsed_seconds = time.perf_counter() - stage1_started_at
        if (
            include_cash_stage
            and allow_borrowing_fallback
            and not enable_borrowing
            and is_no_feasible_solution_error(error)
        ):
            if verbose:
                print(
                    f"No feasible Stage 1 solution after "
                    f"{stage1_elapsed_seconds:.2f}s without financing. "
                    "Rebuilding with borrowing and activating Stage 4...",
                    flush=True,
                )
            tables, metrics = solve_two_stage(
                data,
                solver_name=solver_name,
                solver_time_limit=solver_time_limit,
                relaxation_time_limit=relaxation_time_limit,
                solver_mip_rel_gap=solver_mip_rel_gap,
                verbose=verbose,
                include_cash_stage=include_cash_stage,
                stage3_warm_start=stage3_warm_start,
                enable_borrowing=True,
                allow_borrowing_fallback=False,
            )
            metrics["Unfunded Stage 1 Attempt Seconds"] = float(
                stage1_elapsed_seconds
            )
            metrics["Relaxation Activation Time Limit"] = (
                float(relaxation_time_limit)
                if relaxation_time_limit
                else None
            )
            return tables, metrics
        raise
    stage1_elapsed_seconds = time.perf_counter() - stage1_started_at
    if solver_time_limit:
        solver.options["time_limit"] = float(solver_time_limit)
    else:
        solver.options.pop("time_limit", None)
    if verbose:
        print(
            f"Finished Stage 1: {stage1_results.solver.termination_condition} "
            f"({stage1_elapsed_seconds:.2f}s)",
            flush=True,
        )
    stage1_lower_bound, stage1_upper_bound, stage1_relative_gap = report_result(
        "Stage 1", stage1_results
    )
    stage1_lambda = sum(pyo.value(stage1_model.lambd[order_id]) for order_id in ij)
    stage1_weighted_delay = pyo.value(weighted_delay(stage1_model))
    stage1_completion = sum(
        t * pyo.value(stage1_model.Y[order_id, t]) for order_id in ij for t in periods
    )

    if verbose:
        print(
            "Starting Stage 2: minimize weighted late orders with Stage 1 delay preserved...",
            flush=True,
        )
    stage2_model = build_model(data, enable_borrowing=enable_borrowing)
    stage2_model.keep_lambda = pyo.Constraint(
        expr=(
            weighted_delay(stage2_model)
            <= stage1_weighted_delay + LEXICOGRAPHIC_TOLERANCE
        )
    )
    stage2_model.objective = pyo.Objective(
        expr=weighted_late(stage2_model),
        sense=pyo.minimize,
    )
    stage2_started_at = time.perf_counter()
    stage2_primary_results = solver.solve(stage2_model)
    stage2_elapsed_seconds = time.perf_counter() - stage2_started_at
    if verbose:
        print(
            f"Finished Stage 2 primary objective: "
            f"{stage2_primary_results.solver.termination_condition} "
            f"({stage2_elapsed_seconds:.2f}s)",
            flush=True,
        )
    stage2_lower_bound, stage2_upper_bound, stage2_relative_gap = report_result(
        "Stage 2", stage2_primary_results
    )
    stage2_results = stage2_primary_results

    # Completion tie-break disabled. The cumulative delivery linkage already
    # fixes Y to the exact week full delivery reaches demand, so fixing Deli and
    # solving again cannot improve the selected schedule.
    # stage2_best_weighted_late = pyo.value(weighted_late(stage2_model))
    # stage2_model.objective.deactivate()
    # stage2_model.keep_late_count = pyo.Constraint(
    #     expr=weighted_late(stage2_model) <= stage2_best_weighted_late + 1e-6
    # )
    # for order_id in ij:
    #     for t in periods:
    #         delivery_value = pyo.value(stage2_model.Deli[order_id, t])
    #         if abs(delivery_value) <= 1e-8:
    #             delivery_value = 0.0
    #         stage2_model.Deli[order_id, t].fix(delivery_value)
    # stage2_model.completion_tiebreak_objective = pyo.Objective(
    #     expr=sum(
    #         t * stage2_model.Y[order_id, t]
    #         for order_id in ij
    #         for t in periods
    #     ),
    #     sense=pyo.minimize,
    # )
    # stage2_results = solver.solve(stage2_model)
    stage2_lambda = sum(pyo.value(stage2_model.lambd[order_id]) for order_id in ij)
    stage2_weighted_delay = pyo.value(weighted_delay(stage2_model))
    stage2_late_count = sum(pyo.value(stage2_model.Late[order_id]) for order_id in ij)
    stage2_weighted_late_count = pyo.value(weighted_late(stage2_model))
    stage2_completion = sum(
        t * pyo.value(stage2_model.Y[order_id, t]) for order_id in ij for t in periods
    )

    # Preserve Stage 2 values for reporting before the model is reused for
    # Stage 3. Its incumbent is not submitted by default: Stage 2 optimizes
    # lateness, so its completion sum can be a poor MIP start for Stage 3.
    stage2_report_model = stage2_model.clone() if include_cash_stage else stage2_model
    stage_models = {"Stage 1": stage1_model, "Stage 2": stage2_report_model}
    stage_statuses = {
        "Stage 1": str(stage1_results.solver.termination_condition),
        "Stage 2": str(stage2_results.solver.termination_condition),
    }
    final_model = stage2_model
    final_lambda = stage2_lambda
    final_weighted_delay = stage2_weighted_delay
    final_weighted_late_count = stage2_weighted_late_count
    final_late_count = stage2_late_count
    final_completion = stage2_completion
    stage3_report_model = None
    stage4_model = None
    stage3_elapsed_seconds = 0.0
    stage4_elapsed_seconds = 0.0

    if include_cash_stage:
        if verbose:
            print(
                "Starting Stage 3: minimize total completion time with Stage 1/2 service preserved...",
                flush=True,
            )
        stage3_model = stage2_model
        stage3_model.objective.deactivate()
        stage3_model.keep_stage2_lambda = pyo.Constraint(
            expr=(
                weighted_delay(stage3_model)
                <= stage2_weighted_delay + LEXICOGRAPHIC_TOLERANCE
            )
        )
        stage3_model.keep_late_count = pyo.Constraint(
            expr=(
                weighted_late(stage3_model)
                <= stage2_weighted_late_count + LEXICOGRAPHIC_TOLERANCE
            )
        )

        # A proven zero aggregate service objective implies every nonnegative
        # order-level variable is zero. Fixing them removes unnecessary Stage 3
        # branching while preserving the exact Stage 1/2 optimum.
        service_zero_tolerance = 1e-7
        if abs(stage2_weighted_delay) <= service_zero_tolerance:
            for order_id in ij:
                stage3_model.lambd[order_id].fix(0.0)
        if abs(stage2_weighted_late_count) <= service_zero_tolerance:
            for order_id in ij:
                stage3_model.Late[order_id].fix(0)

        stage3_model.completion_objective = pyo.Objective(
            expr=completion_sum(stage3_model),
            sense=pyo.minimize,
        )
        if verbose:
            warm_start_message = (
                "Submitting the Stage 2 incumbent as the Stage 3 HiGHS MIP start..."
                if stage3_warm_start
                else "Stage 3 MIP start disabled; searching without the Stage 2 incumbent..."
            )
            print(warm_start_message, flush=True)
        stage3_started_at = time.perf_counter()
        stage3_results = solver.solve(stage3_model, warmstart=stage3_warm_start)
        stage3_elapsed_seconds = time.perf_counter() - stage3_started_at
        if verbose:
            print(
                f"Finished Stage 3: {stage3_results.solver.termination_condition} "
                f"({stage3_elapsed_seconds:.2f}s)",
                flush=True,
            )
        stage3_lower_bound, stage3_upper_bound, stage3_relative_gap = report_result(
            "Stage 3", stage3_results
        )
        stage3_lambda = sum(
            pyo.value(stage3_model.lambd[order_id]) for order_id in ij
        )
        stage3_weighted_delay = pyo.value(weighted_delay(stage3_model))
        stage3_late_count = sum(
            pyo.value(stage3_model.Late[order_id]) for order_id in ij
        )
        stage3_weighted_late_count = pyo.value(weighted_late(stage3_model))
        stage3_completion = sum(
            t * pyo.value(stage3_model.Y[order_id, t])
            for order_id in ij
            for t in periods
        )
        stage3_weighted_flow_time = pyo.value(
            priority_weighted_flow_time(stage3_model)
        )
        stage3_weighted_completion_time = pyo.value(
            priority_weighted_completion_time(stage3_model)
        )
        stage3_report_model = (
            stage3_model.clone() if enable_borrowing else stage3_model
        )
        stage_models["Stage 3"] = stage3_report_model
        stage_statuses["Stage 3"] = str(stage3_results.solver.termination_condition)
        final_model = stage3_model
        final_lambda = stage3_lambda
        final_weighted_delay = stage3_weighted_delay
        final_weighted_late_count = stage3_weighted_late_count
        final_late_count = stage3_late_count
        final_completion = stage3_completion

        if enable_borrowing:
            if verbose:
                print(
                    "Starting Stage 4: minimize total borrowing with Stages 1-3 preserved...",
                    flush=True,
                )
            stage4_model = stage3_model
            stage4_model.completion_objective.deactivate()
            stage4_model.keep_stage3_completion = pyo.Constraint(
                expr=(
                    completion_sum(stage4_model)
                    <= stage3_completion + LEXICOGRAPHIC_TOLERANCE
                )
            )
            stage4_model.borrowing_objective = pyo.Objective(
                expr=sum(stage4_model.Borrowing[t] for t in periods),
                sense=pyo.minimize,
            )
            stage4_started_at = time.perf_counter()
            stage4_results = solver.solve(stage4_model, warmstart=False)
            stage4_elapsed_seconds = time.perf_counter() - stage4_started_at
            if verbose:
                print(
                    f"Finished Stage 4: {stage4_results.solver.termination_condition} "
                    f"({stage4_elapsed_seconds:.2f}s)",
                    flush=True,
                )
            stage4_lower_bound, stage4_upper_bound, stage4_relative_gap = (
                report_result("Stage 4", stage4_results)
            )
            stage4_lambda = sum(
                pyo.value(stage4_model.lambd[order_id]) for order_id in ij
            )
            stage4_weighted_delay = pyo.value(weighted_delay(stage4_model))
            stage4_late_count = sum(
                pyo.value(stage4_model.Late[order_id]) for order_id in ij
            )
            stage4_weighted_late_count = pyo.value(weighted_late(stage4_model))
            stage4_completion = pyo.value(completion_sum(stage4_model))
            stage4_borrowing = sum(
                pyo.value(stage4_model.Borrowing[t]) for t in periods
            )
            stage_models["Stage 4"] = stage4_model
            stage_statuses["Stage 4"] = str(
                stage4_results.solver.termination_condition
            )
            final_model = stage4_model
            final_lambda = stage4_lambda
            final_weighted_delay = stage4_weighted_delay
            final_weighted_late_count = stage4_weighted_late_count
            final_late_count = stage4_late_count
            final_completion = stage4_completion

    solve_elapsed_seconds = time.perf_counter() - solve_started_at
    if verbose:
        print(
            f"Completed solve hierarchy in {solve_elapsed_seconds:.2f}s.",
            flush=True,
        )
    tables = model_summary(data, stage_models, stage_statuses)
    metrics = {
        "Stage 1 Solve Seconds": float(stage1_elapsed_seconds),
        "Stage 1 Total Delay": float(stage1_lambda),
        "Stage 1 Weighted Delay": float(stage1_weighted_delay),
        "Stage 1 Completion Sum": float(stage1_completion),
        "Stage 1 Cash_T": float(pyo.value(stage1_model.Cash[max(periods)])),
        "Stage 1 Lower Bound": stage1_lower_bound,
        "Stage 1 Upper Bound": stage1_upper_bound,
        "Stage 1 Relative Gap": stage1_relative_gap,
        "Stage 2 Total Delay": float(stage2_lambda),
        "Stage 2 Weighted Delay": float(stage2_weighted_delay),
        "Stage 2 Weighted Late Count": float(stage2_weighted_late_count),
        "Stage 2 Primary Status": str(
            stage2_primary_results.solver.termination_condition
        ),
        "Stage 2 Completion Sum": float(stage2_completion),
        "Stage 2 Cash_T": float(pyo.value(stage2_report_model.Cash[max(periods)])),
        "Stage 2 Lower Bound": stage2_lower_bound,
        "Stage 2 Upper Bound": stage2_upper_bound,
        "Stage 2 Relative Gap": stage2_relative_gap,
        "Stage 2 Solve Seconds": float(stage2_elapsed_seconds),
        "Final Total Delay": float(final_lambda),
        "Final Weighted Delay": float(final_weighted_delay),
        "Final Weighted Late Count": float(final_weighted_late_count),
        "Final Completion Sum": float(final_completion),
        "Final Cash_T": float(pyo.value(final_model.Cash[max(periods)])),
        "Final Total Orders Not Satisfied": float(final_late_count),
        "Total Orders": len(ij),
        "Time Periods": len(periods),
        "Configured Minimum Overall Delivery Qty": float(
            data["configured_minimum_delivery_qty"]
        ),
        "Effective Minimum Overall Delivery Qty": float(
            data["minimum_overall_delivery_qty"]
        ),
        "Data-driven Minimum Individual Delivery Qty": float(
            data["data_driven_individual_minimum"]
        ),
        "Configured Minimum Individual Delivery Qty": float(
            data["configured_individual_delivery_qty"]
        ),
        "Borrowing Fallback Activated": enable_borrowing,
        "Relaxation Activation Time Limit": (
            float(relaxation_time_limit) if relaxation_time_limit else None
        ),
        "Minimum Borrowing Required": (
            float(sum(pyo.value(final_model.Borrowing[t]) for t in periods))
            if hasattr(final_model, "Borrowing")
            else 0.0
        ),
        "Minimum Total Borrowing Required": (
            float(sum(pyo.value(final_model.Borrowing[t]) for t in periods))
            if hasattr(final_model, "Borrowing")
            else 0.0
        ),
        "Solve Hierarchy Seconds": float(solve_elapsed_seconds),
    }
    if include_cash_stage:
        metrics.update(
            {
                "Stage 3 Total Delay": float(stage3_lambda),
                "Stage 3 Weighted Delay": float(stage3_weighted_delay),
                "Stage 3 Weighted Late Count": float(stage3_weighted_late_count),
                "Stage 3 Completion Sum": float(stage3_completion),
                "Stage 3 Priority-Weighted Flow Time": float(
                    stage3_weighted_flow_time
                ),
                "Stage 3 Priority-Weighted Completion Time": float(
                    stage3_weighted_completion_time
                ),
                "Stage 3 Cash_T": float(
                    pyo.value(stage3_report_model.Cash[max(periods)])
                ),
                "Stage 3 Active Delivery Weeks": int(
                    sum(
                        pyo.value(stage3_report_model.Ship[t]) > 0.5
                        for t in periods
                    )
                ),
                "Stage 3 Lower Bound": stage3_lower_bound,
                "Stage 3 Upper Bound": stage3_upper_bound,
                "Stage 3 Relative Gap": stage3_relative_gap,
                "Stage 3 Warm Start Submitted": stage3_warm_start,
                "Stage 3 Solve Seconds": float(stage3_elapsed_seconds),
            }
        )
    if stage4_model is not None:
        metrics.update(
            {
                "Stage 4 Total Delay": float(stage4_lambda),
                "Stage 4 Weighted Delay": float(stage4_weighted_delay),
                "Stage 4 Weighted Late Count": float(
                    stage4_weighted_late_count
                ),
                "Stage 4 Completion Sum": float(stage4_completion),
                "Stage 4 Minimum Borrowing Required": float(stage4_borrowing),
                "Stage 4 Minimum Total Borrowing Required": float(
                    stage4_borrowing
                ),
                "Stage 4 Cash_T": float(
                    pyo.value(stage4_model.Cash[max(periods)])
                ),
                "Stage 4 Lower Bound": stage4_lower_bound,
                "Stage 4 Upper Bound": stage4_upper_bound,
                "Stage 4 Relative Gap": stage4_relative_gap,
                "Stage 4 Solve Seconds": float(stage4_elapsed_seconds),
            }
        )
    return tables, metrics


def solve_three_stage(
    data: dict,
    solver_name: str = "appsi_highs",
    solver_time_limit: float | None = None,
    relaxation_time_limit: float | None = 30.0,
    solver_mip_rel_gap: float = 0.005,
    verbose: bool = False,
    stage3_warm_start: bool = False,
) -> tuple[dict, dict]:
    return solve_two_stage(
        data,
        solver_name=solver_name,
        solver_time_limit=solver_time_limit,
        relaxation_time_limit=relaxation_time_limit,
        solver_mip_rel_gap=solver_mip_rel_gap,
        verbose=verbose,
        include_cash_stage=True,
        stage3_warm_start=stage3_warm_start,
    )
# %%
def export_results(
    # data: dict,
    # stage_models: dict[str, pyo.ConcreteModel],
    # stage_statuses: dict[str, str],
    tables: dict,
    output_file:  Path
):
    # periods = data["periods"]
    # clients = data["clients"]
    # orders = data["orders"]
    # ij = data["ij"]
    # del_time = data["del_time"]
    # pending_cashschedule = data["pending_cashschedule"]

    #tables= model_summary(data, stage_models, stage_statuses)

    # summary_df = pd.DataFrame(
    #     [
    #         {
    #             "Stage": stage,
    #             "Status": stage_statuses[stage],
    #             "TotalLambda": sum(pyo.value(model.lambd[i, j]) for i, j in ij),
    #             "CompletionSum": sum(t * pyo.value(model.Y[i, j, t]) for i, j in ij for t in periods),
    #             "Cash_T": pyo.value(model.Cash[max(periods)]),
    #         }
    #         for stage, model in stage_models.items()
    #     ]
    # )
    summary_df= tables["Summary"]

    # order_df = pd.DataFrame(
    #     [
    #         {
    #             "Client": i,
    #             "Product": j,
    #             "Due": orders[(i, j)]["Due"],
    #             "Grace": orders[(i, j)]["Grace"],
    #             "Stage1Delay": pyo.value(stage_models["Stage 1"].lambd[i, j]),
    #             "Stage2Delay": pyo.value(stage_models["Stage 2"].lambd[i, j]),
    #             "Stage1Delivery": next((t for t in periods if pyo.value(stage_models["Stage 1"].Y[i, j, t]) > 0.5), None) + del_time[j],
    #             "Stage2Delivery": next((t for t in periods if pyo.value(stage_models["Stage 2"].Y[i, j, t]) > 0.5), None) + del_time[j],
    #         }
    #         for i, j in ij
    #     ]
    # )

    order_df= tables["Orders Summary"]

    # flow_df = pd.DataFrame(
    #     [
    #         {
    #             "Client": i,
    #             "Product": j,
    #             "Period": t,
    #         }
    #         for i, j in ij
    #         for t in periods
    #     ]
    # )

    flow_df= tables["Flow Summary"]

    # cash_df = pd.DataFrame(
    #     [
    #         {
    #             "Period": t,
    #             "PendCash": sum(pending_cashschedule[(i, t)] for i in clients),
    #         }
    #         for t in periods
    #     ]
    # )

    cash_df= tables["Cash Summary"]

    #sensitivity_df = build_sensitivity_report_df()
    sensitivity_df= tables["Sensitivity Report"]

    candidate_files = [output_file, output_file.with_stem(f"{output_file.stem}_copy")]
    last_error = None
    for candidate in candidate_files:
        try:
            # with pd.ExcelWriter(candidate, engine="openpyxl") as writer:
            #     summary_df.to_excel(writer, sheet_name="Summary", index=False)
            #     order_df.to_excel(writer, sheet_name="OrderSummary", index=False)
            #     sensitivity_df.to_excel(writer, sheet_name="SensitivityReport", index=False)
            write_excel_solution(str(candidate), tables)
            return candidate
        except PermissionError as exc:
            last_error = exc
    raise last_error

def print_sensitivity_report() -> None:
    print("\n--- SENSITIVITY REPORT ---")
    print("Highest sensitivity drivers:")
    print("1. Initial cash and pending cash timing.")
    print("   More early cash typically reduces ordering delay and lowers lateness.")
    print("2. Due dates and grace.")
    print("   These directly affect lambda through the due-date constraint.")
    print("3. Raw-material lead time, pipeline time, and delivery time.")
    print("   Any increase pushes completion later and can increase lambda.")
    print("4. Pants grouping.")
    print("   Pants inventory is pooled by group, so one pants order can affect another client's timing.")
    print("5. Raw-material and contractor costs.")
    print("   These matter mainly through the cash-feasibility constraint.")
    print("")
    print("Moderate sensitivity drivers:")
    print("1. Payment delay.")
    print("   This mostly affects cash timing and final cash, but can matter when liquidity is tight.")
    print("2. Order values and advance-cash treatment.")
    print("   These affect OCash and available spending room.")
    print("")
    print("Recommended sensitivity experiments:")
    print("1. Vary Cash0 by -20%, base, +20%.")
    print("2. Shift pending cash receipts earlier and later by 1-2 periods.")
    print("3. Test grace values 1, 2, 3.")
    print("4. Test lead times and pipe time with +/- 1 period.")
    print("5. Compare grouped-pants behavior with a no-grouping experiment model.")
    print("")
    print("Track these outputs in each run:")
    print("1. Stage 1 weighted delay.")
    print("2. Stage 2 weighted late-order count.")
    print("3. Stage 3 unweighted completion sum.")
    print("4. Ending cash as a reported metric only.")


def build_sensitivity_report_df() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"Section": "Highest sensitivity drivers", "Item": "Initial cash and pending cash timing", "Notes": "More early cash typically reduces ordering delay and lowers lateness."},
            {"Section": "Highest sensitivity drivers", "Item": "Due dates and grace", "Notes": "These directly affect lambda through the due-date constraint."},
            {"Section": "Highest sensitivity drivers", "Item": "Lead time, pipeline time, and delivery time", "Notes": "Any increase pushes completion later and can increase lambda."},
            {"Section": "Highest sensitivity drivers", "Item": "Pants grouping", "Notes": "Pants inventory is pooled by group, so one pants order can affect another client's timing."},
            {"Section": "Highest sensitivity drivers", "Item": "Raw-material and contractor costs", "Notes": "These matter mainly through the cash-feasibility constraint."},
            {"Section": "Moderate sensitivity drivers", "Item": "Payment delay", "Notes": "This mostly affects cash timing and final cash, but can matter when liquidity is tight."},
            {"Section": "Moderate sensitivity drivers", "Item": "Order values and advance-cash treatment", "Notes": "These affect OCash and available spending room."},
            {"Section": "Recommended experiments", "Item": "Cash0", "Notes": "Test -20%, base, +20%."},
            {"Section": "Recommended experiments", "Item": "Pending cash timing", "Notes": "Shift receipts earlier and later by 1-2 periods."},
            {"Section": "Recommended experiments", "Item": "Grace", "Notes": "Test values 1, 2, 3."},
            {"Section": "Recommended experiments", "Item": "Lead times and pipe time", "Notes": "Test +/- 1 period."},
            {"Section": "Recommended experiments", "Item": "Pants grouping", "Notes": "Compare grouped-pants behavior with a no-grouping experiment model."},
            {"Section": "Track outputs", "Item": "Stage 1 weighted delay", "Notes": "Primary service objective, weighted by customer priority."},
            {"Section": "Track outputs", "Item": "Stage 2 weighted late-order count", "Notes": "Late-order objective while preserving Stage 1 delay."},
            {"Section": "Track outputs", "Item": "Stage 3 unweighted completion sum", "Notes": "Completion objective while preserving Stage 1 and Stage 2 service."},
            {"Section": "Track outputs", "Item": "Stage 3 priority KPIs", "Notes": "Weighted completion and flow time are reported for comparison but are not optimized."},
            {"Section": "Track outputs", "Item": "Ending cash", "Notes": "Reported metric only; it is not currently optimized."},
            {"Section": "Track outputs", "Item": "Order-level completion and cash-use shifts", "Notes": "Use for operational interpretation."},
        ]
    )


def json_default(value):
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value)
    if isinstance(value, (Path,)):
        return str(value)
    if pd.isna(value):
        return None
    return str(value)


def load_cli_payload(input_path: Path | None, base_dir: Path) -> dict:
    candidates = []
    if input_path:
        candidates.append(input_path)
    candidates.extend([base_dir / "input.json", base_dir / "input" / "input.json"])
    for candidate in candidates:
        if candidate and candidate.is_file():
            with candidate.open("r", encoding="utf-8") as file:
                return json.load(file)
    return {}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the local production planning model.")
    parser.add_argument("-input", "--input", dest="input", help="Optional JSON config input file.")
    parser.add_argument("-output", "--output", dest="output", default="output.json", help="JSON output file.")
    parser.add_argument("--workbook", default=None, help="Excel workbook input file.")
    parser.add_argument("--include-flow-summary", action="store_true", help="Include period-level flow rows in JSON output.")
    parser.add_argument("--include-excel-export", action="store_true", help="Export results to Excel.")
    parser.add_argument(
        "--solver-time-limit",
        type=float,
        default=180.0,
        help="HiGHS time limit in seconds per stage (default: 180).",
    )
    parser.add_argument(
        "--relaxation-time-limit",
        type=float,
        default=30.0,
        help=(
            "Maximum seconds for the initial no-borrow Stage 1 attempt before "
            "borrowing relaxation is activated (default: 30)."
        ),
    )
    parser.add_argument(
        "--solver-mip-rel-gap",
        type=float,
        default=0.005,
        help="HiGHS relative MIP gap (default: 0.005, or 0.5%%).",
    )
    parser.add_argument(
        "--stage3-warm-start",
        action="store_true",
        help=(
            "Experimentally submit the Stage 2 incumbent as the Stage 3 MIP "
            "start. Disabled by default because it can weaken Stage 3 search."
        ),
    )
    parser.add_argument("--quiet", action="store_true", help="Suppress stage progress messages.")
    return parser.parse_args()


def main() -> None:
    base_dir= Path(__file__).resolve().parent
    args = parse_args()
    input_payload = load_cli_payload(Path(args.input) if args.input else None, base_dir)

    include_flow_summary = bool(input_payload.get("include_flow_summary", args.include_flow_summary))
    include_excel_export = bool(input_payload.get("include_excel_export", args.include_excel_export))
    solver_time_limit = input_payload.get("solver_time_limit", args.solver_time_limit)
    relaxation_time_limit = input_payload.get(
        "relaxation_time_limit", args.relaxation_time_limit
    )
    solver_mip_rel_gap = float(
        input_payload.get("solver_mip_rel_gap", args.solver_mip_rel_gap)
    )
    stage3_warm_start = bool(
        input_payload.get("stage3_warm_start", args.stage3_warm_start)
    )
    if not 0 <= solver_mip_rel_gap < 1:
        raise ValueError("solver_mip_rel_gap must be between 0 (inclusive) and 1 (exclusive).")
    if relaxation_time_limit is not None and float(relaxation_time_limit) <= 0:
        raise ValueError("relaxation_time_limit must be greater than zero.")
    workbook_setting = input_payload.get("workbook", args.workbook)
    if workbook_setting:
        workbook_path = Path(workbook_setting)
        if not workbook_path.is_absolute():
            cwd_candidate = Path.cwd() / workbook_path
            module_candidate = base_dir / workbook_path
            workbook_path = (
                cwd_candidate
                if cwd_candidate.is_file() or not module_candidate.is_file()
                else module_candidate
            )
    else:
        workbook_path = base_dir / "new2_clean_data_20_clients.xlsx"

    output_path = Path(input_payload.get("output", args.output))
    if not output_path.is_absolute():
        output_path = Path.cwd() / output_path

    print(f"Using workbook: {workbook_path}", flush=True)
    print(f"Writing JSON output to: {output_path}", flush=True)
    if include_excel_export:
        print(f"Excel export enabled: {output_path.with_suffix('.xlsx')}", flush=True)
    if solver_time_limit:
        print(f"Solver time limit: {solver_time_limit} seconds per stage", flush=True)
    if relaxation_time_limit:
        print(
            "Borrowing relaxation activation time limit: "
            f"{relaxation_time_limit} seconds",
            flush=True,
        )
    print(f"Solver relative MIP gap: {solver_mip_rel_gap:.4%}", flush=True)
    print(f"Stage 3 warm start enabled: {stage3_warm_start}", flush=True)
    input_sheets = pd.read_excel(workbook_path, sheet_name=None)
    data = load_excel_data(workbook_path)
    optimization_started_at = time.perf_counter()
    try:
        tables, metrics = solve_three_stage(
            data,
            solver_time_limit=float(solver_time_limit) if solver_time_limit else None,
            relaxation_time_limit=(
                float(relaxation_time_limit) if relaxation_time_limit else None
            ),
            solver_mip_rel_gap=solver_mip_rel_gap,
            verbose=not args.quiet,
            stage3_warm_start=stage3_warm_start,
        )
    finally:
        optimization_elapsed_seconds = time.perf_counter() - optimization_started_at
        print(
            f"Total optimization wall time: {optimization_elapsed_seconds:.2f}s.",
            flush=True,
        )
    export_tables = dict(tables)
    for sheet_name, sheet_df in input_sheets.items():
        export_tables[f"Input_{sheet_name}"] = sheet_df

    solution= {
        "Summary": tables["Summary"].to_dict(orient="records"),
        "Orders Summary": tables["Orders Summary"].to_dict(orient="records"),
        #"Flow Summary": tables["Flow Summary"].to_dict(orient="records"),
        "Cash Summary": tables["Cash Summary"].to_dict(orient="records"),
        "Borrowing Summary": tables["Borrowing Summary"].to_dict(
            orient="records"
        ),
        "Stage Delivery Summary": tables["Stage Delivery Summary"].to_dict(
            orient="records"
        ),
        "Future Receipts": tables["Future Receipts"].to_dict(orient="records"),
        "Sensitivity Report": tables["Sensitivity Report"].to_dict(orient="records"),
    }

    if include_flow_summary:
        solution["Flow Summary"]= tables["Flow Summary"].to_dict(orient="records")

    output = {
        "solution": solution,
        "statistics": {
            "result": {
                "value": metrics["Final Cash_T"],
                "custom": metrics,
            }
        },
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as file:
        json.dump(output, file, indent=2, default=json_default)

    if include_excel_export:
        excel_path = output_path.with_suffix(".xlsx")
        write_excel_solution(str(excel_path), export_tables)

    print(f"JSON output written to {output_path}")
    if include_excel_export:
        print(f"Excel output written to {output_path.with_suffix('.xlsx')}")


# %%
if __name__ == "__main__":
    main()
