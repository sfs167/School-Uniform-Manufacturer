from __future__ import annotations

import json
import math
from pathlib import Path
import sys
from copy import deepcopy

import numpy as np
import pandas as pd
import pyomo.environ as pyo
import pytest


MODULE_DIR = Path(__file__).resolve().parent
if str(MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR))

import main as planner


TOL = 1e-6


def write_test_workbook(
    path: Path,
    *,
    progress: pd.DataFrame | None = None,
    client_product_updates: dict[str, float] | None = None,
    cash_parameters: pd.DataFrame | None = None,
) -> Path:
    orders = pd.DataFrame(
        [
            {
                "OrderID": "A-shirt",
                "Client": "A",
                "Product": "shirt",
                "Demand": 100,
                "Value": 1_000,
                "OrderDay": 1,
                "Due": 6,
                "Grace": 2,
            },
            {
                "OrderID": "B-pants",
                "Client": "B",
                "Product": "pants",
                "Demand": 80,
                "Value": 900,
                "OrderDay": 1,
                "Due": 7,
                "Grace": 2,
            },
            {
                "OrderID": "C-shirt",
                "Client": "C",
                "Product": "shirt",
                "Demand": 60,
                "Value": 800,
                "OrderDay": 2,
                "Due": 8,
                "Grace": 2,
            },
        ]
    )
    clients_products = pd.DataFrame(
        {
            "Clients": ["A", "B", "C"],
            "Products": ["shirt", "pants", np.nan],
            "Advance Clients": ["A", np.nan, np.nan],
            "Good Clients": ["B", np.nan, np.nan],
            "Bad Clients": ["C", np.nan, np.nan],
            "base_cash": [100_000.0, np.nan, np.nan],
            "AdvanceCashPct": [0.50, np.nan, np.nan],
            "GoodCashPct": [0.30, np.nan, np.nan],
            "BadCashPct": [0.10, np.nan, np.nan],
            "AdvanceCompletionCashPct": [0.50, np.nan, np.nan],
            "GoodCompletionCashPct": [0.60, np.nan, np.nan],
            "BadCompletionCashPct": [0.60, np.nan, np.nan],
            "AdvanceDelayedCashPct": [0.00, np.nan, np.nan],
            "GoodDelayedCashPct": [0.10, np.nan, np.nan],
            "BadDelayedCashPct": [0.30, np.nan, np.nan],
            "MinimumOverallDeliveryQty": [20.0, np.nan, np.nan],
            "MinimumIndividualDeliveryQty": [10.0, np.nan, np.nan],
        }
    )
    for column, value in (client_product_updates or {}).items():
        clients_products.loc[0, column] = value

    sheets = {
        "Orders": orders,
        "PantGroups": pd.DataFrame(
            {"Client": ["A", "B", "C"], "PantGroup": ["G1", "G1", "G1"]}
        ),
        "PaymentDelay": pd.DataFrame(
            {"Client": ["A", "B", "C"], "PaymentDelay": [0, 1, 2]}
        ),
        "ProductParams": pd.DataFrame(
            {
                "Product": ["shirt", "pants"],
                "RMLead": [1, 1],
                "RMCost": [2.0, 2.0],
                "ContractCost": [1.0, 1.0],
                "PipeTime": [1, 1],
                "DeliveryTime": [1, 1],
            }
        ),
        "PendingCash": pd.DataFrame(
            {"Client": ["A", "B", "C"], "Period": [2, 2, 2], "PendCash": [0, 0, 0]}
        ),
        "Cash": (
            cash_parameters
            if cash_parameters is not None
            else pd.DataFrame({"Period": [1], "Cash": [100_000.0]})
        ),
        "ValueTable": pd.DataFrame({"Reference": ["Ignored by current model"]}),
        "Clients-Products": clients_products,
        "OrderProgress": (
            progress
            if progress is not None
            else pd.DataFrame(columns=planner.PROGRESS_COLUMNS)
        ),
    }
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        for sheet_name, frame in sheets.items():
            frame.to_excel(writer, sheet_name=sheet_name, index=False)
    return path


@pytest.fixture(scope="module")
def workbook_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return write_test_workbook(tmp_path_factory.mktemp("planner") / "input.xlsx")


@pytest.fixture(scope="module")
def data(workbook_path: Path) -> dict:
    return planner.load_excel_data(workbook_path)


@pytest.fixture(scope="module")
def solved_stage1(data: dict):
    model = planner.build_model(data)
    model.objective = pyo.Objective(
        expr=sum(model.lambd[order_id] for order_id in model.ij),
        sense=pyo.minimize,
    )
    solver = pyo.SolverFactory("appsi_highs")
    results = solver.solve(model)
    return model, results


@pytest.fixture(scope="module")
def three_stage(data: dict):
    return planner.solve_three_stage(
        data,
        solver_time_limit=30,
        solver_mip_rel_gap=0.0,
        verbose=False,
    )


def assert_active_constraints_satisfied(model, tolerance: float = TOL) -> None:
    for component in model.component_objects(pyo.Constraint, active=True):
        for index in component:
            constraint = component[index]
            body = pyo.value(constraint.body)
            if constraint.has_lb():
                assert body >= pyo.value(constraint.lower) - tolerance, (
                    f"{constraint.name} violates its lower bound"
                )
            if constraint.has_ub():
                assert body <= pyo.value(constraint.upper) + tolerance, (
                    f"{constraint.name} violates its upper bound"
                )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Raw_Material-Ordered", "raw material ordered"),
        (" production COMPLETE ", "production complete"),
        (None, ""),
    ],
)
def test_normalize_stage(raw, expected):
    assert planner.normalize_stage(raw) == expected


@pytest.mark.parametrize(
    ("delivery", "due", "grace", "expected"),
    [
        (29, 27, 2, 0.0),
        (30, 27, 2, 1.0),
        (32, 27, 2, 3.0),
    ],
)
def test_operational_delay_uses_delivery_week_after_grace(
    delivery, due, grace, expected
):
    assert planner.operational_delay_weeks(delivery, due, grace) == expected


def test_ensure_order_ids_adds_stable_ids_and_suffixes():
    frame = pd.DataFrame(
        {
            "Client": ["A", "A", "B"],
            "Product": ["shirt", "shirt", "pants"],
        }
    )
    result = planner.ensure_order_ids(frame)
    assert result["OrderID"].tolist() == ["A-shirt-1", "A-shirt-2", "B-pants"]


def test_ensure_order_ids_rejects_duplicates():
    frame = pd.DataFrame(
        {
            "OrderID": ["same", "same"],
            "Client": ["A", "B"],
            "Product": ["shirt", "pants"],
        }
    )
    with pytest.raises(ValueError, match="OrderID must be unique"):
        planner.ensure_order_ids(frame)


@pytest.mark.parametrize(
    ("client", "expected"),
    [("A", "Advance"), ("B", "Good"), ("C", "Bad")],
)
def test_client_category(client, expected):
    assert planner.client_category(client, ["A"], ["B"]) == expected


def test_load_excel_data_builds_sets_horizon_and_order_indexes(data):
    assert data["ij"] == ["A-shirt", "B-pants", "C-shirt"]
    assert data["periods"] == list(range(1, 11))
    assert data["ipants"] == ["B-pants"]
    assert set(data["inonpants"]) == {"A-shirt", "C-shirt"}
    assert data["Client_product"]["B"] == ["B-pants"]
    assert data["group_pants_pairs"]["G1"] == ["B-pants"]


def test_cash_parameters_override_base_cash_and_set_horizon(tmp_path):
    path = write_test_workbook(
        tmp_path / "cash_parameters.xlsx",
        cash_parameters=pd.DataFrame(
            {
                "Parameter": ["Cash0", "TimeHorizon"],
                "Value": [125_000, 12],
            }
        ),
    )

    loaded = planner.load_excel_data(path)

    assert loaded["base_cash"] == 125_000
    assert loaded["Cash_0"] > 125_000
    assert loaded["required_horizon"] == 10
    assert loaded["configured_horizon"] == 12
    assert loaded["periods"] == list(range(1, 13))


def test_cash_horizon_rejects_due_grace_outside_horizon(tmp_path):
    path = write_test_workbook(
        tmp_path / "short_horizon.xlsx",
        cash_parameters=pd.DataFrame(
            {
                "Parameter": ["Cash0", "TimeHorizon"],
                "Value": [125_000, 9],
            }
        ),
    )

    with pytest.raises(ValueError, match="requires at least 10 weeks"):
        planner.load_excel_data(path)


def test_cash_percentages_and_priority_weights(data):
    assert data["upfront_pct_by_category"] == {
        "Advance": 0.5,
        "Good": 0.3,
        "Bad": 0.1,
    }
    assert data["Immediate_value_table"] == {
        "A-shirt": 500.0,
        "B-pants": 540.0,
        "C-shirt": 480.0,
    }
    assert data["Delayed_value_table"] == {
        "A-shirt": 0.0,
        "B-pants": 90.0,
        "C-shirt": 240.0,
    }
    assert data["priority_weight"] == {"A": 3.0, "B": 2.0, "C": 1.0}
    assert data["Cash_0"] == pytest.approx(100_850.0)


def test_invalid_cash_percentages_are_rejected(tmp_path: Path):
    path = write_test_workbook(
        tmp_path / "bad_cash.xlsx",
        client_product_updates={"GoodDelayedCashPct": 0.2},
    )
    with pytest.raises(ValueError, match="Good cash percentages must total 1.0"):
        planner.load_excel_data(path)


@pytest.mark.parametrize(
    "column",
    ["MinimumOverallDeliveryQty", "MinimumIndividualDeliveryQty"],
)
def test_negative_delivery_minimum_is_rejected(tmp_path: Path, column: str):
    path = write_test_workbook(
        tmp_path / f"negative_{column}.xlsx",
        client_product_updates={column: -1},
    )
    with pytest.raises(ValueError, match=f"{column} must be nonnegative"):
        planner.load_excel_data(path)


def test_order_progress_updates_all_remaining_quantities(tmp_path: Path):
    progress = pd.DataFrame(
        [
            {
                "OrderID": "A-shirt",
                "Client": "A",
                "Product": "shirt",
                "CurrentStage": "Raw Material Ordered",
                "Quantity": 20,
                "ExpectedAvailablePeriod": 4,
                "CashAlreadyPaid": 40,
                "Notes": "reference only",
            },
            {
                "OrderID": "B-pants",
                "Client": "B",
                "Product": "pants",
                "CurrentStage": "Dispatched",
                "Quantity": 30,
                "ExpectedAvailablePeriod": 5,
                "CashAlreadyPaid": 90,
                "Notes": "in transit",
            },
            {
                "OrderID": "C-shirt",
                "Client": "C",
                "Product": "shirt",
                "CurrentStage": "Delivered",
                "Quantity": 10,
                "ExpectedAvailablePeriod": 1,
                "CashAlreadyPaid": 30,
                "Notes": "complete portion",
            },
        ]
    )
    loaded = planner.load_excel_data(
        write_test_workbook(tmp_path / "progress.xlsx", progress=progress)
    )

    assert loaded["fixed_rm_arrival"]["A-shirt", 4] == 20
    assert loaded["remaining_raw_order_qty"]["A-shirt"] == 80
    assert loaded["fixed_production_ready"]["B-pants", 1] == 30
    assert loaded["fixed_delivery"]["B-pants", 5] == 30
    assert loaded["remaining_raw_order_qty"]["B-pants"] == 50
    assert loaded["remaining_delivery_qty"]["B-pants"] == 50
    assert loaded["already_delivered"]["C-shirt"] == 10
    assert loaded["remaining_delivery_qty"]["C-shirt"] == 50
    assert loaded["earliest_y"] == {
        "A-shirt": 1,
        "B-pants": 1,
        "C-shirt": 1,
    }
    # CashAlreadyPaid is intentionally reference-only and must not inflate cash.
    assert loaded["Cash_0"] == pytest.approx(100_850.0)


def test_progress_cannot_exceed_order_demand(tmp_path: Path):
    progress = pd.DataFrame(
        [
            {
                "OrderID": "A-shirt",
                "Client": "A",
                "Product": "shirt",
                "CurrentStage": "Delivered",
                "Quantity": 101,
                "ExpectedAvailablePeriod": 1,
            }
        ]
    )
    with pytest.raises(ValueError, match="OrderProgress quantity exceeds demand"):
        planner.load_excel_data(
            write_test_workbook(tmp_path / "excess_progress.xlsx", progress=progress)
        )


def test_earliest_completion_weeks_and_binary_fixes(data):
    model = planner.build_model(data)
    assert data["earliest_y"] == {
        "A-shirt": 3,
        "B-pants": 3,
        "C-shirt": 4,
    }
    for order_id in data["ij"]:
        for period in data["periods"]:
            if period < data["earliest_y"][order_id]:
                assert model.Y[order_id, period].fixed
                assert pyo.value(model.Y[order_id, period]) == 0
            else:
                assert not model.Y[order_id, period].fixed


def test_late_variable_domain_can_be_binary_or_relaxed(data):
    binary_model = planner.build_model(data, late_binary=True)
    relaxed_model = planner.build_model(data, late_binary=False)
    assert all(binary_model.Late[o].is_binary() for o in data["ij"])
    assert all(
        relaxed_model.Late[o].lb == 0 and relaxed_model.Late[o].ub == 1
        for o in data["ij"]
    )
    assert not any(relaxed_model.Late[o].is_binary() for o in data["ij"])


def test_model_builds_expected_core_constraints(data):
    model = planner.build_model(data)
    expected = {
        "order_condition",
        "invnonpants",
        "invpants",
        "orderlimit",
        "production_delivery_linkage",
        "deliverylimit",
        "overall_delivery_minimum",
        "overall_delivery_activation",
        "individual_delivery_minimum",
        "individual_delivery_activation",
        "completion_uses_delivery_activity",
        "cumulative_delivery_completion_linkage",
        "cumulative_delivery_before_completion",
        "yij_summation",
        "duedate_linkage",
        "late_link",
        "cash_flow",
        "cash_feasibility",
        "order_cash_linkage",
        "future_receipts_linkage",
    }
    active_names = {
        component.local_name
        for component in model.component_objects(pyo.Constraint, active=True)
    }
    assert expected <= active_names


def test_borrowing_variable_is_weekly_and_only_present_when_enabled(data):
    normal_model = planner.build_model(data)
    borrowing_model = planner.build_model(data, enable_borrowing=True)

    assert not hasattr(normal_model, "Borrowing")
    assert hasattr(borrowing_model, "Borrowing")
    assert borrowing_model.Borrowing.is_indexed()
    assert set(borrowing_model.Borrowing.index_set()) == set(data["periods"])
    assert all(borrowing_model.Borrowing[t].lb == 0 for t in data["periods"])


def test_stage1_solves_and_all_constraints_hold(solved_stage1):
    model, results = solved_stage1
    assert str(results.solver.termination_condition).lower() == "optimal"
    assert_active_constraints_satisfied(model)


def test_material_order_and_delivery_totals_match_remaining_demand(
    data, solved_stage1
):
    model, _ = solved_stage1
    for order_id in data["ij"]:
        ordered = sum(pyo.value(model.O[order_id, t]) for t in data["periods"])
        delivered = sum(
            pyo.value(model.Deli[order_id, t]) for t in data["periods"]
        )
        assert ordered == pytest.approx(data["remaining_raw_order_qty"][order_id])
        assert delivered == pytest.approx(data["remaining_delivery_qty"][order_id])


def test_no_raw_material_is_ordered_before_order_day(data, solved_stage1):
    model, _ = solved_stage1
    for order_id, order in data["orders"].items():
        for period in data["periods"]:
            if period < order["OrderDay"]:
                assert pyo.value(model.O[order_id, period]) == pytest.approx(0.0)


def test_completion_binary_is_unique_and_matches_full_delivery(data, solved_stage1):
    model, _ = solved_stage1
    for order_id in data["ij"]:
        selected = [
            t for t in data["periods"] if pyo.value(model.Y[order_id, t]) > 0.5
        ]
        assert len(selected) == 1
        completion_week = selected[0]
        cumulative = 0.0
        first_full_week = None
        for period in data["periods"]:
            cumulative += pyo.value(model.Deli[order_id, period])
            cumulative += data["fixed_delivery"][order_id, period]
            if period == 1:
                cumulative += data["already_delivered"][order_id]
            if cumulative >= data["orders"][order_id]["Demand"] - TOL:
                first_full_week = period
                break
        assert completion_week == first_full_week


def test_dispatch_and_individual_delivery_minimums_hold(data, solved_stage1):
    model, _ = solved_stage1
    for period in data["periods"]:
        total = sum(pyo.value(model.Deli[o, period]) for o in data["ij"])
        ship = pyo.value(model.Ship[period])
        if ship > 0.5:
            assert total + TOL >= data["minimum_overall_delivery_qty"]
        else:
            assert total <= TOL
        for order_id in data["ij"]:
            quantity = pyo.value(model.Deli[order_id, period])
            active = pyo.value(model.Deliver[order_id, period])
            if active > 0.5:
                assert quantity + TOL >= data["minimum_individual_delivery_qty"][order_id]
            else:
                assert quantity <= TOL


def test_cash_balance_and_receipt_components_are_consistent(data, solved_stage1):
    model, _ = solved_stage1
    previous_cash = data["Cash_0"]
    for period in data["periods"]:
        pending = sum(data["pending_cashschedule"][i, period] for i in data["clients"])
        immediate = sum(pyo.value(model.Ocash[i, period]) for i in data["clients"])
        future = sum(
            pyo.value(model.FutureReceipts[i, period]) for i in data["clients"]
        )
        spending = sum(
            data["raw_material_cost"][data["orders"][o]["Product"]]
            * pyo.value(model.O[o, period])
            + data["contract_cost"][data["orders"][o]["Product"]]
            * pyo.value(model.X[o, period])
            for o in data["ij"]
        )
        expected = previous_cash + pending + immediate + future - spending
        actual = pyo.value(model.Cash[period])
        assert actual == pytest.approx(expected, abs=TOL)
        assert actual >= -TOL
        previous_cash = actual


def test_three_stage_hierarchy_and_reporting(data, three_stage):
    tables, metrics = three_stage
    summary = tables["Summary"].set_index("Stage")

    assert list(summary.index) == ["Stage 1", "Stage 2", "Stage 3"]
    assert set(summary["Status"].str.lower()) == {"optimal"}
    assert summary.loc["Stage 2", "Total Delay"] <= (
        summary.loc["Stage 1", "Total Delay"]
        + planner.LEXICOGRAPHIC_TOLERANCE
        + TOL
    )
    assert summary.loc["Stage 3", "Total Delay"] <= (
        summary.loc["Stage 2", "Total Delay"]
        + planner.LEXICOGRAPHIC_TOLERANCE
        + TOL
    )
    assert summary.loc["Stage 3", "Completion Time"] <= (
        summary.loc["Stage 2", "Completion Time"]
        + planner.LEXICOGRAPHIC_TOLERANCE
        + TOL
    )
    assert metrics["Stage 3 Warm Start Submitted"] is False
    assert metrics["Stage 3 Relative Gap"] == pytest.approx(0.0)
    assert metrics["Stage 1 Solve Seconds"] >= 0.0
    assert metrics["Stage 2 Solve Seconds"] >= 0.0
    assert metrics["Stage 3 Solve Seconds"] >= 0.0
    assert metrics["Solve Hierarchy Seconds"] >= (
        metrics["Stage 1 Solve Seconds"]
        + metrics["Stage 2 Solve Seconds"]
        + metrics["Stage 3 Solve Seconds"]
    )
    assert metrics["Borrowing Fallback Activated"] is False
    assert metrics["Minimum Borrowing Required"] == pytest.approx(0.0)


def test_stage3_warm_start_remains_available_as_an_explicit_experiment(data):
    _, metrics = planner.solve_three_stage(
        data,
        solver_time_limit=30,
        solver_mip_rel_gap=0.0,
        verbose=False,
        stage3_warm_start=True,
    )
    assert metrics["Stage 3 Warm Start Submitted"] is True


def test_summary_tables_are_complete_and_internally_consistent(data, three_stage):
    tables, _ = three_stage
    orders = tables["Orders Summary"]
    cash = tables["Cash Summary"]
    flow = tables["Flow Summary"]
    future = tables["Future Receipts"]
    borrowing = tables["Borrowing Summary"]

    assert len(orders) == len(data["ij"])
    assert set(orders["OrderID"]) == set(data["ij"])
    assert (orders["Stage3 Delay"] >= -TOL).all()
    assert set(orders["Status"]) <= {"On Time", "Slight Delay", "Delayed"}
    assert len(cash) == len(data["periods"])
    assert len(flow) == len(data["ij"]) * len(data["periods"])
    assert len(borrowing) == len(data["periods"])
    assert borrowing["Borrowing"].sum() == pytest.approx(0.0)
    assert {
        "ImmediateCompletionCash",
        "FutureReceipts",
        "OrderCash",
    } <= set(cash.columns)
    assert {
        "Minimum Individual Delivery Quantity",
        "Configured Minimum Individual Delivery Quantity",
        "Small Order Minimum Exception",
    } <= set(flow.columns)
    assert {
        "Expected Receipt Week",
        "Future Receipt Amount",
        "Within Production Horizon",
    } <= set(future.columns)


def test_sensitivity_report_has_no_duplicate_or_stale_stage3_rows():
    report = planner.build_sensitivity_report_df()
    assert not report.duplicated(["Section", "Item"]).any()
    stage3 = report[report["Item"].str.contains("Stage 3", na=False)]
    assert set(stage3["Item"]) == {
        "Stage 3 unweighted completion sum",
        "Stage 3 priority KPIs",
    }
    assert not stage3["Notes"].str.contains(
        "introduced by customer priority", case=False
    ).any()


def test_excel_export_contains_expected_sheets(tmp_path: Path, three_stage):
    tables, _ = three_stage
    output = tmp_path / "solution.xlsx"
    planner.write_excel_solution(str(output), tables)

    assert output.is_file()
    with pd.ExcelFile(output) as workbook:
        assert {
            "Summary",
            "Order_Summary",
            "Flow_Summary",
            "Cash_Summary",
            "Borrowing_Summary",
            "Stage_Delivery_Summary",
            "Future_Receipts",
            "Sensitivity_Report",
        } <= set(workbook.sheet_names)
    exported_summary = pd.read_excel(output, sheet_name="Summary")
    pd.testing.assert_frame_equal(
        exported_summary.reset_index(drop=True),
        tables["Summary"].reset_index(drop=True),
        check_dtype=False,
    )


def test_infeasible_cash_automatically_activates_stage4_borrowing(data):
    insolvent = deepcopy(data)
    insolvent["Cash_0"] = 0.0
    insolvent["pending_cashschedule"] = {
        key: 0.0 for key in insolvent["pending_cashschedule"]
    }
    insolvent["Immediate_value_table"] = {
        order_id: 0.0 for order_id in insolvent["ij"]
    }
    insolvent["Delayed_value_table"] = {
        order_id: 0.0 for order_id in insolvent["ij"]
    }
    insolvent["Value_table"] = {
        order_id: 0.0 for order_id in insolvent["ij"]
    }

    tables, metrics = planner.solve_three_stage(
        insolvent,
        solver_time_limit=30,
        solver_mip_rel_gap=0.0,
        verbose=False,
    )

    summary = tables["Summary"].set_index("Stage")
    expected_cost = sum(
        insolvent["remaining_raw_order_qty"][order_id]
        * insolvent["raw_material_cost"][
            insolvent["orders"][order_id]["Product"]
        ]
        + insolvent["remaining_delivery_qty"][order_id]
        * insolvent["contract_cost"][
            insolvent["orders"][order_id]["Product"]
        ]
        for order_id in insolvent["ij"]
    )

    assert list(summary.index) == ["Stage 1", "Stage 2", "Stage 3", "Stage 4"]
    assert metrics["Borrowing Fallback Activated"] is True
    assert metrics["Relaxation Activation Time Limit"] == pytest.approx(30.0)
    assert metrics["Unfunded Stage 1 Attempt Seconds"] >= 0.0
    assert metrics["Minimum Borrowing Required"] == pytest.approx(expected_cost)
    assert metrics["Minimum Total Borrowing Required"] == pytest.approx(
        expected_cost
    )
    assert metrics["Stage 4 Minimum Borrowing Required"] == pytest.approx(
        expected_cost
    )
    assert metrics["Stage 4 Solve Seconds"] >= 0.0
    assert summary.loc["Stage 4", "Total Borrowing"] == pytest.approx(
        expected_cost
    )
    borrowing = tables["Borrowing Summary"]
    assert borrowing["Borrowing"].sum() == pytest.approx(expected_cost)
    assert borrowing["Cumulative Borrowing"].iloc[-1] == pytest.approx(
        expected_cost
    )
    assert (borrowing["Borrowing"] >= -TOL).all()


def test_excel_sheet_name_is_unique_and_excel_safe():
    used: set[str] = set()
    first = planner.excel_sheet_name("A/very:long*invalid?sheet[name]", used)
    second = planner.excel_sheet_name("A/very:long*invalid?sheet[name]", used)
    assert len(first) <= 31
    assert len(second) <= 31
    assert first != second
    assert not any(character in first for character in "[]:*?/\\")


def test_cli_payload_precedence_and_json_conversion(tmp_path: Path):
    default = tmp_path / "input.json"
    explicit = tmp_path / "explicit.json"
    default.write_text(json.dumps({"source": "default"}), encoding="utf-8")
    explicit.write_text(json.dumps({"source": "explicit"}), encoding="utf-8")

    assert planner.load_cli_payload(explicit, tmp_path) == {"source": "explicit"}
    assert planner.load_cli_payload(None, tmp_path) == {"source": "default"}
    assert planner.json_default(np.int64(2)) == 2
    assert planner.json_default(np.float64(2.5)) == 2.5
    assert planner.json_default(Path("result.xlsx")) == "result.xlsx"
    assert planner.json_default(np.nan) is None


def test_real_workbook_loads_and_model_builds_with_earliest_y_fixes():
    workbook = MODULE_DIR / "new2_clean_data_20_clients.xlsx"
    loaded = planner.load_excel_data(workbook)
    model = planner.build_model(loaded)

    assert len(loaded["ij"]) == 64
    assert len(loaded["periods"]) == 34
    assert len(set(loaded["ij"])) == len(loaded["ij"])
    fixed_count = 0
    for order_id in loaded["ij"]:
        for period in loaded["periods"]:
            if period < loaded["earliest_y"][order_id]:
                assert model.Y[order_id, period].fixed
                fixed_count += 1
    assert fixed_count > 0
