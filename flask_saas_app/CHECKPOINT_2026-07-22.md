# Flask SaaS Export and Stress-Scenario Checkpoint

Checkpoint date: 2026-07-22
Application: `flask_saas_app`
Model source: `nextmv_test/main.py`
Previous reference: `CHECKPOINT_2026-07-20.md`
Status: accepted reference checkpoint

This checkpoint preserves the 2026-07-20 model/UI baseline and adds fast,
run-consistent Excel reporting, explicit current-progress reporting, and
editable stress scenarios.

## Reference files

| File | SHA256 |
| --- | --- |
| `nextmv_test/main.py` | `8D3AB2D1FC1DB771EB0062C498EFC777A9D079595E99839D69A03C52CC90D2EC` |
| `flask_saas_app/app.py` | `88168D15C3EB632EE97A767D5B79ED4A57625203C8F8EBE8CD1F1F38CD71A793` |
| `flask_saas_app/static/app.js` | `B45996901A3ED195934505760AA874A75053FFE700FE8A78B5048A62940074B3` |
| `flask_saas_app/static/styles.css` | `24BDE58D2390D9947F3AD4AB22433021CCB6AC50D77CC5CEB87596766D1E80D1` |
| `flask_saas_app/templates/index.html` | `E2AF4763CBBF4215C19241DBA0D3B5AC32E8E5DCC2E0FB86BB5EA42D20191F10` |
| `flask_saas_app/test_app.py` | `6B9E49FC430DA1DC806B6FD0B663C6E196DD7FBD7F589F476FEC4C1B810D2B83` |

## Excel export contract

- `/api/solve` assigns an unguessable run ID and caches the exact solved
  tables, metrics, and prepared input sheets.
- `/api/export-excel` accepts that run ID and never invokes the solver.
- The first download serializes the cached result; repeated downloads reuse
  the cached Excel bytes.
- The cache retains the eight most recent runs, supporting concurrent local
  users without mixing reports.
- Restarting the Flask process clears the cache; users then rerun optimization
  before exporting.
- A process-wide solver guard prevents overlapping Pyomo solves. A second run
  receives HTTP 409 with a clear wait message instead of entering Pyomo's
  non-thread-safe output capture.
- Direct `python app.py` startup disables Flask's debug reloader, preventing
  duplicate server/solver processes.

Excel reports begin with:

1. `Run_Overview`: run scope, order count, existing progress, opening cash,
   horizon, borrowing status, and solve time.
2. `Current_Progress`: current stage, already-progressed quantity and percent,
   remaining quantities, expected availability, cash already paid, planned
   delivery week, and notes for every order.

The existing model result sheets and prepared `Input_*` sheets remain present.

## Stress scenarios

| Scenario | Applied change |
| --- | --- |
| Baseline plan | Bundled workbook, unchanged |
| Low opening cash | Cash0 and base cash set to Rs 500,000 |
| Tight due dates | Grace set to zero for all orders |
| High demand | Demand and order value increased by 50% |
| Mixed order progress | Six orders placed at different current stages |
| Long payment delays | Good +8 weeks; Bad +12 weeks |
| Large delivery batches | Individual minimum 1,000; overall minimum 5,000 |
| Combined pressure | Low cash, 25% growth, no grace, delayed receipts, progress, and large batches |

Each scenario uses the same workbook contract, opens in the intelligent input
editor, remains fully editable, and is validated by `load_excel_data` before it
is considered supported.

## Verification

```text
59 pytest tests passed
All eight scenario workbooks passed the model input contract
Excel export regression proves the solver is not called during download
Python compilation passed
JavaScript syntax check passed
```

Run verification:

```powershell
python -m pytest .\flask_saas_app\test_app.py .\nextmv_test\test_main.py -q
python -m py_compile .\flask_saas_app\app.py .\nextmv_test\main.py
node --check .\flask_saas_app\static\app.js
```
