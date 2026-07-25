# Flask SaaS Runtime and Diagnostics Checkpoint

Checkpoint date: 2026-07-23
Application: `flask_saas_app`
Model source: `nextmv_test/main.py`
Previous reference: `CHECKPOINT_2026-07-22.md`
Status: accepted reference checkpoint

This checkpoint retains the intelligent workbook editor, stress scenarios,
cached Excel reporting, current-progress reporting, and SaaS dashboard from the
previous checkpoint. It adds runtime diagnostics, permanent solver logging,
duplicate-server protection, and active-tab-only chart rendering.

## Reference files

| File | SHA256 |
| --- | --- |
| `nextmv_test/main.py` | `8D3AB2D1FC1DB771EB0062C498EFC777A9D079595E99839D69A03C52CC90D2EC` |
| `nextmv_test/test_main.py` | `A797D4796D795FBDBB293857222BB5D86CE267A788568115AFAE97A853654991` |
| `flask_saas_app/app.py` | `435F2E1B0CC3EC70A845FB400F12F29D9D73473EE327DA85B1C2382A32DC2207` |
| `flask_saas_app/test_app.py` | `D5EAE7A4695B12B8B1FA3141E468D5B8109040D5F3C95241566F473A0DBC6909` |
| `flask_saas_app/static/app.js` | `26A6D70C7D1F588B161DFA621C55F58DE7ACF3D2E2C96D9A89ADE62C24467DC5` |
| `flask_saas_app/static/styles.css` | `24BDE58D2390D9947F3AD4AB22433021CCB6AC50D77CC5CEB87596766D1E80D1` |
| `flask_saas_app/templates/index.html` | `E2AF4763CBBF4215C19241DBA0D3B5AC32E8E5DCC2E0FB86BB5EA42D20191F10` |
| `flask_saas_app/data/new2_clean_data_20_clients.xlsx` | `3E3E2FF073C19E30526962E1AAC45226C0C6DA53666FD30D74840ACCB0BB49FC` |
| `flask_saas_app/requirements.txt` | `6BBFCA8D5892A32E1DBEFB30E53425784D373A004887BCD85A37E733BD54F8DA` |

## Runtime safeguards

- Direct startup acquires a machine-wide lock for port 5000. A second Flask
  process exits instead of silently serving the same application twice.
- The operating system releases the lock when the process exits or is
  terminated.
- A process-level solve lock still rejects overlapping optimization requests
  with HTTP 409.
- Flask's debug reloader remains disabled, preventing a parent and child process
  from each loading the optimizer.
- Solver output is permanently enabled with `SOLVER_VERBOSE = True`, so the
  PowerShell window shows every stage start, termination condition, elapsed
  time, bound, gap, hierarchy time, and total optimization time.

## Runtime diagnostics

Every solve response records:

- Selected scenario
- Deterministic 16-character input-workbook fingerprint
- Workbook preparation time
- Model solve time
- Response construction time
- Total server request time

The browser reports solver, server, and render times separately after a
successful run. The Flask log emits a matching `solve_complete` entry with the
scenario and input fingerprint, allowing a slow browser request to be matched
to the exact server-side solve.

The dashboard now renders only the active result tab. Production, order, and
cash charts are built when their tab is opened instead of all being generated
immediately after optimization. This reduces post-solve browser work without
changing the model result.

## Application benchmark

The accepted controlled reference run used:

- Workbook: `flask_saas_app/data/new2_clean_data_20_clients.xlsx`
- Orders: 64
- Horizon: 34 weeks
- Input fingerprint: `d9ec81ad3e4e8250`
- Solver time limit: 180 seconds per stage
- Relative MIP gap target: 0.5%
- Stage 3 warm start: disabled
- Borrowing fallback: not activated

| Stage | Termination | Elapsed | Lower bound | Upper bound | Gap |
| --- | --- | ---: | ---: | ---: | ---: |
| Stage 1 | Optimal | 26.26 s | 0 | 0 | 0.0000% |
| Stage 2 | Optimal | 4.68 s | 0 | 0 | 0.0000% |
| Stage 3 | Optimal | 11.68 s | 693 | 696 | 0.4310% |

- Solve hierarchy: 43.68 seconds
- Total optimization wall time: 43.73 seconds
- Stage 3 completion objective: 696 completion-weeks

This is a reproducibility reference, not a runtime guarantee. CPU contention,
power mode, thermal throttling, workbook edits, and MIP search variation can
change elapsed time. The server lock removes duplicate Flask instances as a
source of hidden concurrent solver load.

## Excel and scenario behavior

- Excel download reuses the exact cached result and does not rerun Pyomo.
- Reports include `Run_Overview`, `Current_Progress`, model output tables, and
  prepared `Input_*` sheets.
- Eight editable scenarios remain supported: baseline, low cash, tight due
  dates, high demand, mixed order progress, long payment delays, large delivery
  batches, and combined pressure.
- Scenario workbooks are generated from the Flask bundled workbook and
  validated through the same model input loader before use.

The repository-level `stress_test` folder is a separate model test-data set.
Its generator currently uses `nextmv_test/new2_clean_data_20_clients.xlsx`, not
the Flask bundled workbook. Those files must therefore be regenerated or
explicitly compared before being treated as exact Flask baseline artifacts.

## Verification

Confirmed on 2026-07-23:

```text
21 Flask application tests passed
39 model tests passed
60 combined tests passed
Python compilation passed
JavaScript syntax check passed
```

Run verification from the repository root:

```powershell
python -m pytest .\flask_saas_app\test_app.py .\nextmv_test\test_main.py -q
python -m py_compile .\flask_saas_app\app.py .\nextmv_test\main.py
node --check .\flask_saas_app\static\app.js
```

Run the accepted application:

```powershell
python .\flask_saas_app\app.py
```

Open `http://127.0.0.1:5000`.
