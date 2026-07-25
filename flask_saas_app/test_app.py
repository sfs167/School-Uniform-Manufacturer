from io import BytesIO
from pathlib import Path

import pandas as pd
import pytest

import flask_saas_app.app as flask_app


def test_workbook_payload_adds_finalized_model_settings():
    sheets = {
        "Clients-Products": pd.DataFrame(
            {"Clients": ["A"], "Products": ["shirt"]}
        )
    }

    payload = flask_app.workbook_payload(sheets)
    clients_products = payload["sheets"]["Clients-Products"]
    first_row = clients_products["rows"][0]

    assert first_row["GoodCompletionCashPct"] == 0.6
    assert first_row["BadCompletionCashPct"] == 0.6
    assert first_row["GoodDelayedCashPct"] == 0.1
    assert first_row["BadDelayedCashPct"] == 0.3
    assert first_row["MinimumOverallDeliveryQty"] == 500
    assert first_row["MinimumIndividualDeliveryQty"] == 500


def test_order_summary_uses_highest_available_stage_and_operational_status():
    tables = {
        "Orders Summary": pd.DataFrame(
            [
                {
                    "OrderID": "A-shirt",
                    "Client": "A",
                    "Product": "shirt",
                    "Demand": 100,
                    "Due": 8,
                    "Grace": 2,
                    "Stage2 Delivery": 12,
                    "Stage3 Delivery": 10,
                    "Stage4 Delivery": 9,
                    "Stage2 Delay": 2,
                    "Delay (weeks)": 0,
                    "Status": "On Time",
                }
            ]
        )
    }

    summary = flask_app.order_summary_from_tables(tables, {})

    assert summary.loc[0, "Expected Completion Week"] == 9
    assert summary.loc[0, "Delay (weeks)"] == 0
    assert summary.loc[0, "Status"] == "On Time"


def test_cash_adapter_reports_cost_components_and_weekly_borrowing():
    tables = {
        "Cash Summary": pd.DataFrame(
            [
                {
                    "Period": 1,
                    "Cash": 500,
                    "PendCash": 20,
                    "ImmediateCompletionCash": 30,
                    "FutureReceipts": 10,
                    "OrderCash": 40,
                    "Borrowing": 75,
                    "Cumulative Borrowing": 75,
                }
            ]
        ),
        "Flow Summary": pd.DataFrame(
            [
                {
                    "Period": 1,
                    "Product": "shirt",
                    "Ordered Quantity": 2,
                    "Production Quantity": 3,
                }
            ]
        ),
    }
    sheets = {
        "ProductParams": pd.DataFrame(
            [
                {
                    "Product": "shirt",
                    "RMCost": 100,
                    "ContractCost": 35,
                }
            ]
        )
    }

    cash = flask_app.cash_from_tables(tables, sheets)

    assert cash.loc[0, "cashIn"] == 60
    assert cash.loc[0, "rawMaterialPayment"] == 200
    assert cash.loc[0, "contractorPayment"] == 105
    assert cash.loc[0, "cashOut"] == 305
    assert cash.loc[0, "borrowing"] == 75
    assert cash.loc[0, "cumulativeBorrowing"] == 75


def test_solve_prepared_sheets_uses_finalized_solver(monkeypatch):
    captured = {}

    monkeypatch.setattr(flask_app, "load_excel_data", lambda path: {"source": path})

    def fake_solve(data, **kwargs):
        captured["data"] = data
        captured["kwargs"] = kwargs
        return {"Summary": pd.DataFrame()}, {"Solve Hierarchy Seconds": 1.0}

    monkeypatch.setattr(flask_app, "solve_three_stage", fake_solve)
    tables, metrics, prepared_path = flask_app.solve_prepared_sheets(
        {"Orders": pd.DataFrame([{"OrderID": "A-shirt"}])}
    )
    try:
        assert "Summary" in tables
        assert metrics["Solve Hierarchy Seconds"] == 1.0
        assert captured["kwargs"] == {
            "solver_time_limit": 180.0,
            "relaxation_time_limit": 180.0,
            "solver_mip_rel_gap": 0.005,
            "verbose": True,
            "stage3_warm_start": False,
        }
    finally:
        Path(prepared_path).unlink(missing_ok=True)


def test_defaults_endpoint_preserves_intelligent_editor_payload():
    client = flask_app.app.test_client()

    response = client.get("/api/defaults")

    assert response.status_code == 200
    payload = response.get_json()
    assert "inputWorkbook" in payload
    assert "relationships" in payload["inputWorkbook"]
    assert "OrderProgress" in payload["inputWorkbook"]["sheets"]
    assert payload["openingCash"] == 5_600_000
    assert payload["planningHorizon"] == 34
    assert payload["minimumPlanningHorizon"] == 34


def test_dashboard_has_single_row_six_card_kpi_strip():
    client = flask_app.app.test_client()

    response = client.get("/")
    html = response.get_data(as_text=True)
    css = (Path(flask_app.app.root_path) / "static" / "styles.css").read_text(
        encoding="utf-8"
    )

    assert response.status_code == 200
    assert html.count('<article class="kpi">') == 6
    assert "grid-template-columns: repeat(6" in css
    assert "overflow-x: auto" in css


def test_high_level_inputs_synchronize_cash_parameters_and_base_cash():
    sheets = {
        "Orders": pd.DataFrame([{"Due": 8, "Grace": 2}]),
        "Clients-Products": pd.DataFrame([{"base_cash": 100}]),
        "Cash": pd.DataFrame(
            {"Parameter": ["Cash0", "TimeHorizon"], "Value": [100, 10]}
        ),
        "OrderProgress": pd.DataFrame(),
    }

    updated = flask_app.apply_high_level_inputs(sheets, 250_000, 12)

    assert updated["Clients-Products"].loc[0, "base_cash"] == 250_000
    assert flask_app.get_cash_parameter(updated, "Cash0") == 250_000
    assert flask_app.get_cash_parameter(updated, "TimeHorizon") == 12


def test_high_level_inputs_reject_short_horizon_with_recommendation():
    sheets = {
        "Orders": pd.DataFrame([{"Due": 8, "Grace": 3}]),
        "Clients-Products": pd.DataFrame([{"base_cash": 100}]),
        "Cash": pd.DataFrame(
            {"Parameter": ["Cash0", "TimeHorizon"], "Value": [100, 11]}
        ),
        "OrderProgress": pd.DataFrame(),
    }

    with pytest.raises(ValueError, match="Use 11 weeks or more"):
        flask_app.apply_high_level_inputs(sheets, 100, 10)


def test_stress_scenarios_are_available_and_editable():
    client = flask_app.app.test_client()

    listing = client.get("/api/scenarios")
    mixed = client.get("/api/scenarios/mixed_progress")

    assert listing.status_code == 200
    assert len(listing.get_json()["scenarios"]) == 8
    assert mixed.status_code == 200
    workbook = mixed.get_json()["inputWorkbook"]
    assert workbook["sheets"]["OrderProgress"]["rows"]
    assert workbook["sheets"]["OrderProgress"]["rows"][0]["CurrentStage"] == "Raw Material Ordered"


@pytest.mark.parametrize(
    "scenario_id",
    [scenario["id"] for scenario in flask_app.STRESS_SCENARIOS],
)
def test_every_stress_scenario_satisfies_model_input_contract(tmp_path, scenario_id):
    sheets = flask_app.apply_stress_scenario(
        flask_app.read_workbook_sheets(flask_app.DEFAULT_WORKBOOK), scenario_id
    )
    workbook_path = tmp_path / f"{scenario_id}.xlsx"
    flask_app.write_workbook_sheets(sheets, workbook_path)

    data = flask_app.load_excel_data(workbook_path)

    assert data["orders"]
    assert max(data["periods"]) >= data["required_horizon"]


def test_current_progress_report_explains_existing_work():
    sheets = {
        "Orders": pd.DataFrame(
            [{"OrderID": "A-shirt", "Client": "A", "Product": "shirt", "Demand": 1000}]
        ),
        "OrderProgress": pd.DataFrame(
            [
                {
                    "OrderID": "A-shirt",
                    "Client": "A",
                    "Product": "shirt",
                    "CurrentStage": "In Production",
                    "Quantity": 400,
                    "ExpectedAvailablePeriod": 5,
                    "CashAlreadyPaid": 25000,
                    "Notes": "Work underway",
                }
            ]
        ),
    }
    tables = {
        "Orders Summary": pd.DataFrame(
            [
                {
                    "OrderID": "A-shirt",
                    "Remaining Raw Order Qty": 600,
                    "Already Delivered Qty": 0,
                    "Remaining Delivery Qty": 1000,
                    "Stage3 Delivery": 9,
                }
            ]
        )
    }

    report = flask_app.current_progress_report(sheets, tables)

    assert report.loc[0, "Current Status"] == "In Production"
    assert report.loc[0, "Already Progressed Qty"] == 400
    assert report.loc[0, "Progress %"] == 40
    assert report.loc[0, "Input Remaining Qty"] == 600
    assert report.loc[0, "Expected Available Week"] == 5
    assert report.loc[0, "Cash Already Paid"] == 25000


def test_excel_export_reuses_cached_solution_and_contains_progress(monkeypatch):
    flask_app.RUN_CACHE.clear()
    sheets = {
        "Orders": pd.DataFrame(
            [
                {
                    "OrderID": "A-shirt",
                    "Client": "A",
                    "Product": "shirt",
                    "Demand": 1000,
                    "Due": 8,
                    "Grace": 2,
                }
            ]
        ),
        "OrderProgress": pd.DataFrame(
            [
                {
                    "OrderID": "A-shirt",
                    "Client": "A",
                    "Product": "shirt",
                    "CurrentStage": "Raw Material Available",
                    "Quantity": 300,
                    "ExpectedAvailablePeriod": 1,
                    "CashAlreadyPaid": 10000,
                    "Notes": "In stock",
                }
            ]
        ),
        "Cash": pd.DataFrame(
            {"Parameter": ["Cash0", "TimeHorizon"], "Value": [5600000, 10]}
        ),
        "Clients-Products": pd.DataFrame([{"base_cash": 5600000}]),
    }
    tables = {
        "Summary": pd.DataFrame([{"Stage": "Stage 3", "Status": "optimal"}]),
        "Orders Summary": pd.DataFrame(
            [
                {
                    "OrderID": "A-shirt",
                    "Remaining Raw Order Qty": 700,
                    "Already Delivered Qty": 0,
                    "Remaining Delivery Qty": 1000,
                    "Stage3 Delivery": 9,
                }
            ]
        ),
    }
    run_id = flask_app.cache_solved_run(
        tables, {"Solve Hierarchy Seconds": 12.5}, sheets
    )
    monkeypatch.setattr(
        flask_app,
        "solve_prepared_sheets",
        lambda *_args, **_kwargs: pytest.fail("export must not solve the model again"),
    )

    response = flask_app.app.test_client().post(
        "/api/export-excel", json={"runId": run_id}
    )

    assert response.status_code == 200
    workbook = pd.ExcelFile(BytesIO(response.data))
    assert workbook.sheet_names[:2] == ["Run_Overview", "Current_Progress"]
    progress = pd.read_excel(BytesIO(response.data), sheet_name="Current_Progress")
    assert progress.loc[0, "Current Status"] == "Raw Material Available"
    assert progress.loc[0, "Already Progressed Qty"] == 300


def test_concurrent_solver_request_is_rejected_without_entering_pyomo():
    assert flask_app.SOLVE_LOCK.acquire(blocking=False)
    try:
        response = flask_app.app.test_client().post("/api/solve")
    finally:
        flask_app.SOLVE_LOCK.release()

    assert response.status_code == 409
    assert "Another optimization is already running" in response.get_json()["error"]


def test_server_instance_lock_rejects_second_process(tmp_path, monkeypatch):
    monkeypatch.setattr(flask_app, "gettempdir", lambda: str(tmp_path))
    first_lock = flask_app.acquire_server_instance_lock(5500)
    try:
        with pytest.raises(RuntimeError, match="already running"):
            flask_app.acquire_server_instance_lock(5500)
    finally:
        first_lock.close()

    replacement_lock = flask_app.acquire_server_instance_lock(5500)
    replacement_lock.close()
