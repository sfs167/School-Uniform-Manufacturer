# Model Stress Inputs

All workbooks use the same sheet structure as
`nextmv_test/new2_clean_data_20_clients.xlsx`.

| Workbook | Purpose |
| --- | --- |
| `01_low_opening_cash.xlsx` | Reduces base cash from Rs 5,000,000 to Rs 500,000. |
| `02_tight_due_dates.xlsx` | Removes all grace weeks while retaining original due weeks. |
| `03_high_demand.xlsx` | Increases demand and order values by 50%. |
| `04_mixed_order_progress.xlsx` | Exercises six different in-progress order stages. |
| `05_long_payment_delays.xlsx` | Adds 8 weeks for Good clients and 12 weeks for Bad clients. |
| `06_large_delivery_batches.xlsx` | Uses a 1,000-unit individual and 5,000-unit overall delivery minimum. |
| `07_combined_stress.xlsx` | Combines low cash, 25% growth, no grace, long payment delays, progress, and large batches. |

Run one scenario from the project root:

```powershell
python .\nextmv_test\main.py --workbook .\stress_test\01_low_opening_cash.xlsx --output .\stress_test\01_low_opening_cash_output.json --include-excel-export --include-flow-summary --solver-time-limit 180
```

Regenerate every workbook after changing the base input:

```powershell
python .\stress_test\generate_stress_inputs.py
```

Generate JSON, Excel, and log outputs for every stress workbook:

```powershell
python .\stress_test\run_stress_tests.py
```
