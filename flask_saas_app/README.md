# SmartFactory Planner Flask App

Current accepted reference: [`CHECKPOINT_2026-07-23.md`](CHECKPOINT_2026-07-23.md)

Separate Flask version of the production planning and cash flow optimizer.

This app does not modify the Streamlit app or the model file. It imports:

```text
../nextmv_test/main.py
```

The bundled default workbook is:

```text
data/new2_clean_data_20_clients.xlsx
```

## Run Locally

```powershell
cd C:\Users\Sohel_16\OneDrive\Documents\dummy_project
python -m pip install -r .\flask_saas_app\requirements.txt
python .\flask_saas_app\app.py
```

Open:

```text
http://127.0.0.1:5000
```

## Notes

- Uses the finalized Pyomo/HiGHS hierarchy through `solve_three_stage`.
- Runs weighted-delay, weighted-late-order, and completion-time stages with a
  180-second per-stage limit and 0.5% MIP gap.
- If the cash-constrained model has no feasible solution within the 180-second
  feasibility window, the model activates weekly borrowing and minimizes the
  total financing required in Stage 4.
- No Nextmv credentials are required.
- Users can run the bundled workbook or upload an `.xlsx` input workbook.
- The scenario selector provides baseline, low-cash, tight-date, high-demand,
  mixed-progress, payment-delay, large-batch, and combined stress inputs. Every
  scenario remains editable in the intelligent workbook editor.
- Excel export reuses the exact cached dashboard solution and does not run the
  optimizer again. Reports begin with Run Overview and Current Progress sheets.
- Gantt stages are business-friendly labels derived from the model timeline:
  - Material Ordered
  - Raw Material Arrival
  - Production Start
  - Production Ready
  - Dispatch / Delivery
  - Customer Delivery Complete
