from __future__ import annotations

from copy import copy
from pathlib import Path
import shutil

from openpyxl import load_workbook


ROOT = Path(__file__).resolve().parents[1]
BASE_WORKBOOK = ROOT / "nextmv_test" / "new2_clean_data_20_clients.xlsx"
OUTPUT_DIR = Path(__file__).resolve().parent


def headers(ws) -> dict[str, int]:
    return {
        str(cell.value): cell.column
        for cell in ws[1]
        if cell.value is not None
    }


def ensure_column(ws, name: str) -> int:
    mapping = headers(ws)
    if name in mapping:
        return mapping[name]
    column = ws.max_column + 1
    source = ws.cell(1, ws.max_column)
    target = ws.cell(1, column, name)
    if source.has_style:
        target._style = copy(source._style)
    return column


def set_first_value(ws, column_name: str, value) -> None:
    column = ensure_column(ws, column_name)
    ws.cell(2, column, value)
    for row in range(3, ws.max_row + 1):
        ws.cell(row, column, None)


def scale_orders(ws, demand_factor: float, value_factor: float) -> None:
    mapping = headers(ws)
    for row in range(2, ws.max_row + 1):
        demand = float(ws.cell(row, mapping["Demand"]).value)
        value = float(ws.cell(row, mapping["Value"]).value)
        ws.cell(row, mapping["Demand"], int(round(demand * demand_factor / 50) * 50))
        ws.cell(row, mapping["Value"], int(round(value * value_factor)))


def set_grace(ws, grace: int) -> None:
    column = headers(ws)["Grace"]
    for row in range(2, ws.max_row + 1):
        ws.cell(row, column, grace)


def extend_payment_delays(ws, good_extra: int, bad_extra: int) -> None:
    mapping = headers(ws)
    client_col = mapping["Client"]
    delay_col = mapping["PaymentDelay"]
    clients_ws = ws.parent["Clients-Products"]
    client_headers = headers(clients_ws)
    good = {
        clients_ws.cell(row, client_headers["Good Clients"]).value
        for row in range(2, clients_ws.max_row + 1)
    }
    bad = {
        clients_ws.cell(row, client_headers["Bad Clients"]).value
        for row in range(2, clients_ws.max_row + 1)
    }
    for row in range(2, ws.max_row + 1):
        client = ws.cell(row, client_col).value
        delay = int(ws.cell(row, delay_col).value or 0)
        if client in good:
            ws.cell(row, delay_col, delay + good_extra)
        elif client in bad:
            ws.cell(row, delay_col, delay + bad_extra)


def replace_progress(ws, rows: list[list]) -> None:
    if ws.max_row > 1:
        ws.delete_rows(2, ws.max_row - 1)
    for row in rows:
        ws.append(row)


def save_scenario(name: str, mutate) -> Path:
    target = OUTPUT_DIR / name
    shutil.copy2(BASE_WORKBOOK, target)
    workbook = load_workbook(target)
    mutate(workbook)
    workbook.save(target)
    return target


def progress_rows() -> list[list]:
    return [
        ["A-shirt", "A", "shirt", "Raw Material Ordered", 500, 3, 0, "Supplier order placed"],
        ["B-pants", "B", "pants", "Raw Material Available", 500, 1, 0, "Material in stock"],
        ["C-shirt", "C", "shirt", "In Production", 500, 4, 0, "Contractor work underway"],
        ["D-blazer", "D", "blazer", "Production Ready", 500, 1, 0, "Awaiting dispatch"],
        ["E-shirt", "E", "shirt", "Dispatched", 500, 4, 0, "In delivery"],
        ["F-pants", "F", "pants", "Delivered", 500, 1, 39002, "Cash already reflected in base cash"],
    ]


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    save_scenario(
        "01_low_opening_cash.xlsx",
        lambda wb: set_first_value(wb["Clients-Products"], "base_cash", 500_000),
    )

    save_scenario(
        "02_tight_due_dates.xlsx",
        lambda wb: set_grace(wb["Orders"], 0),
    )

    save_scenario(
        "03_high_demand.xlsx",
        lambda wb: scale_orders(wb["Orders"], 1.5, 1.5),
    )

    save_scenario(
        "04_mixed_order_progress.xlsx",
        lambda wb: replace_progress(wb["OrderProgress"], progress_rows()),
    )

    save_scenario(
        "05_long_payment_delays.xlsx",
        lambda wb: extend_payment_delays(wb["PaymentDelay"], 8, 12),
    )

    def batching_limits(wb) -> None:
        ws = wb["Clients-Products"]
        set_first_value(ws, "MinimumIndividualDeliveryQty", 1_000)
        set_first_value(ws, "MinimumOverallDeliveryQty", 5_000)

    save_scenario("06_large_delivery_batches.xlsx", batching_limits)

    def combined(wb) -> None:
        set_first_value(wb["Clients-Products"], "base_cash", 500_000)
        set_first_value(wb["Clients-Products"], "MinimumIndividualDeliveryQty", 1_000)
        set_first_value(wb["Clients-Products"], "MinimumOverallDeliveryQty", 5_000)
        scale_orders(wb["Orders"], 1.25, 1.25)
        set_grace(wb["Orders"], 0)
        extend_payment_delays(wb["PaymentDelay"], 8, 12)
        replace_progress(wb["OrderProgress"], progress_rows())

    save_scenario("07_combined_stress.xlsx", combined)

    print(f"Generated stress workbooks in {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
