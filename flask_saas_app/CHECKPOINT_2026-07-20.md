# Flask SaaS Checkpoint

Checkpoint date: 2026-07-20
Application: `flask_saas_app`
Model source: `nextmv_test/main.py`
Status: accepted reference checkpoint

This checkpoint records the integrated model, workbook contract, solver
settings, intelligent input workflow, reporting behavior, and dashboard state.
Future changes should be compared against this document and the regression
suite before this checkpoint is replaced.

## Reference files

| File | SHA256 |
| --- | --- |
| `nextmv_test/main.py` | `60485298C01F3BD3FE4AF02A82BB50F1392A5E80C63CF45383FC820702AAEEE8` |
| `flask_saas_app/app.py` | `0F8012972D79B64834B5C8E6A6A276032C1A65418EE9E00F6A3B8493480A6BBE` |
| `flask_saas_app/data/new2_clean_data_20_clients.xlsx` | `3E3E2FF073C19E30526962E1AAC45226C0C6DA53666FD30D74840ACCB0BB49FC` |
| `flask_saas_app/static/app.js` | `DB251B7931BAA27EA1C20F17F40C3CD54D8D8844886254B38A66C1643D56CDE9` |
| `flask_saas_app/static/styles.css` | `24BDE58D2390D9947F3AD4AB22433021CCB6AC50D77CC5CEB87596766D1E80D1` |
| `flask_saas_app/templates/index.html` | `D27D4679FA09DC1B378618B86F026849868F545F2E87929B361D8ACFA17790FE` |
| `flask_saas_app/test_app.py` | `0A7D3CE149405875A4568F4348E89751DCE60BF5E49B8A11D51EACB7AA9F04D6` |

## Solver hierarchy

- Solver interface: `appsi_highs`
- Stage time limit: 180 seconds
- Unfunded feasibility/borrowing activation window: 180 seconds
- Relative MIP gap: 0.005 (0.5%)
- Lexicographic preservation tolerance: `1e-4`
- Stage 3 warm start: disabled
- Stage 1: minimize priority-weighted delay
- Stage 2: minimize priority-weighted late orders while preserving Stage 1
- Stage 3: minimize total completion time while preserving Stages 1 and 2
- Stage 4: activated only after the unfunded attempt has no feasible solution;
  preserves service and completion objectives and minimizes weekly borrowing

Borrowing adds cash capacity only. It does not relax demand, production,
delivery, completion, due-date, or progress constraints.

## Default workbook contract

The bundled workbook contains 20 clients, 64 orders, six products, and these
model sheets:

```text
Clients-Products, Orders, PantGroups, PaymentDelay, ProductParams,
PendingCash, Cash, ValueTable, OrderProgress
```

The `Cash` sheet is a `Parameter / Value` table and is authoritative for:

| Parameter | Value |
| --- | ---: |
| `Cash0` | Rs 5,600,000 |
| `TimeHorizon` | 34 weeks |

`Clients-Products.base_cash` is also Rs 5,600,000 so the workbook and editor
remain consistent. Flask synchronizes both values whenever Opening Cash is
changed.

The payment percentages physically stored in `Clients-Products` are:

| Category | Upfront | Immediate completion | Delayed balance |
| --- | ---: | ---: | ---: |
| Advance | 0.50 | 0.50 | 0.00 |
| Good | 0.30 | 0.60 | 0.10 |
| Bad | 0.10 | 0.60 | 0.30 |

Each category must total 1.0. The workbook also stores 500-unit configured
minimums for overall dispatch and individual-order delivery.

## Horizon behavior

- `TimeHorizon` is read from the Cash parameter table.
- The minimum required horizon is the maximum of all `Due + Grace` values and
  all populated OrderProgress expected-availability periods.
- The horizon is inclusive: 34 means weeks `1..34`.
- The intelligent editor recalculates the minimum after input changes.
- A selected horizon below the minimum is highlighted with a recommendation
  and blocked before solving.
- Direct model use also raises a clear validation error for an undersized
  horizon.

## Intelligent input editor

- Every model sheet remains editable in the browser.
- Rows can be added, edited, or deleted.
- OrderProgress uses predefined stage options.
- Client/product/order relationships are shown in Input Review.
- Changed rows and linked values require confirmation before optimization.
- Uploaded workbooks use the same validation and suggestion workflow.
- High-level Opening Cash and Planning Horizon controls are written back into
  the prepared workbook before model loading.

## Reporting and export

- Dashboard reporting automatically uses the highest solved stage: Stage 3 in
  normal runs and Stage 4 when financing fallback is active.
- User-facing delay is based on final customer delivery against `Due + Grace`.
- Cash reporting includes raw-material payments, contractor payments,
  immediate receipts, delayed receipts, weekly borrowing, and cumulative
  borrowing.
- Receipts outside the horizon remain in Future Receivables with expected week.
- Excel export includes model outputs and all prepared input sheets.

## UI checkpoint

- Fixed sidebar and dark operations header
- Welcome view before the first optimization run
- Six semantic KPI cards in one non-wrapping strip
- Equal KPI dimensions with horizontal scrolling on narrow screens
- Lucide KPI icons and distinct service, cash, orders, delay, outflow, and
  financing accents
- Client, product, and timeline filters
- Overview, Production Schedule, Orders, and Cash Flow tabs
- Interactive chart/table order focus and scrollable data surfaces

## Verification

Checkpoint verification completed with:

```text
47 pytest tests passed
Python compilation passed
JavaScript syntax check passed
GET /, static assets, and GET /api/defaults returned HTTP 200
```

Run the regression suite with:

```powershell
python -m pytest .\flask_saas_app\test_app.py .\nextmv_test\test_main.py -q
node --check .\flask_saas_app\static\app.js
```

Run the application with:

```powershell
python .\flask_saas_app\app.py
```

Then open `http://127.0.0.1:5000`.
