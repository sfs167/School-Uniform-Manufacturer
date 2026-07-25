# Production Planning Model Baseline

Baseline date: 2026-07-18
Documentation refreshed: 2026-07-23
Baseline model: `nextmv_test/main.py`
Baseline input: `nextmv_test/new2_clean_data_20_clients.xlsx`

This document records the accepted model configuration before further
performance or formulation experiments. New changes should be compared against
the benchmark and invariants below.

## Baseline benchmark

The confirmed benchmark was generated with 64 orders over 34 weekly periods.

| Stage | Objective | Status | Objective value | Cash at horizon |
| --- | --- | --- | ---: | ---: |
| Stage 1 | Minimize priority-weighted delay | Optimal | 0 weighted delay | Rs 450,118.00 |
| Stage 2 | Minimize priority-weighted late orders while preserving Stage 1 | Optimal | 0 weighted late orders | Rs 630,305.20 |
| Stage 3 | Minimize unweighted total completion time while preserving Stages 1 and 2 | Time limit | 747 completion-weeks | Rs 755,500.00 |

Stage 3 proof status at 180 seconds:

- Lower bound: 739
- Incumbent/upper bound: 747
- Relative gap: 1.0710%
- Priority-weighted flow time: 1,147
- Priority-weighted completion time: 1,359
- Stage 3 warm start submitted: no

The Stage 3 result is the best known incumbent, not a proven optimum. A result
of 747 or 748 can occur in a time-limited MIP search; compare the bound, gap,
service metrics, and schedule rather than only the incumbent.

The normal baseline remains a three-stage model with no borrowing. A fourth
stage is activated only as a financing fallback when Stage 1 has no feasible
solution under the original nonnegative-cash constraints.

## Solver baseline

- Solver interface: `appsi_highs`
- Solver engine: HiGHS
- Time limit: 180 seconds per stage
- Target relative MIP gap: 0.005 (0.5%)
- Lexicographic objective-preservation tolerance: `1e-4`
- Stage 3 MIP start: disabled by default
- Command-line opt-in experiment: `--stage3-warm-start`

The Stage 2 incumbent is not submitted to Stage 3 by default. Stage 2 minimizes
late orders and produced a completion sum of 939, which is a poor start for the
Stage 3 completion objective. In the controlled benchmark, explicitly submitting
it degraded Stage 3 from 739/747 (1.0710%) to 739/749 (1.3351%).

## Lexicographic objectives

### Stage 1: service delay

Minimize:

```text
sum(customer_priority_weight[client] * delay[order])
```

Customer weights are:

- Advance: 3
- Good: 2
- Bad: 1

### Stage 2: late-order count

Preserve the Stage 1 weighted-delay value, then minimize:

```text
sum(customer_priority_weight[client] * late_binary[order])
```

The old completion tie-break is disabled. The exact cumulative completion
linkage determines the completion binary from actual cumulative delivery.

### Stage 3: total completion time

Preserve Stage 1 weighted delay and Stage 2 weighted late count, then minimize:

```text
sum(week * completion_binary[order, week])
```

Stage 3 is intentionally unweighted. Priority-weighted completion and flow time
remain reporting KPIs only. Ending cash is also reported but is not optimized.

When the preserved aggregate delay or late count is proven zero, the associated
nonnegative order-level variables are fixed to zero in Stage 3 to reduce search.

Objective values carried from one stage to the next use a `1e-4` preservation
tolerance. This absorbs solver feasibility noise without permitting a
meaningful one-week deterioration. Physical flow, demand, cash, and progress
constraints retain their own stricter feasibility treatment.

## Time and horizon

- Every period represents one week.
- The horizon is `max(Due + Grace)` from the Orders sheet.
- If OrderProgress contains a later expected-availability week, the horizon is
  extended to include it.
- The period set is inclusive: a horizon of 34 creates weeks `1..34`.
- Completion is production completion; customer delivery completion adds the
  product-specific `DeliveryTime`.

## Order identity and batches

- Every accepted order has a unique `OrderID`.
- Multiple orders may use the same `(Client, Product)` pair as long as their
  `OrderID` values differ.
- Material ordering, production, and delivery variables are weekly quantities,
  so an order may be processed and delivered in partial batches.
- Total planned delivery plus completed/fixed progress must equal order demand.
- Total new raw-material ordering equals the remaining uncovered raw quantity.

## Order progress

The optional `OrderProgress` sheet uses:

```text
OrderID, Client, Product, CurrentStage, Quantity,
ExpectedAvailablePeriod, CashAlreadyPaid, Notes
```

Supported normalized stages:

| Input stage | Model treatment |
| --- | --- |
| Raw Material Ordered | Fixed future raw-material arrival |
| Raw Material Available | Initial raw-material inventory |
| In Production | Fixed future production-ready quantity |
| Production Ready / Awaiting Delivery | Production-ready quantity available in week 1 |
| Dispatched / In Delivery | Production-ready in week 1 and fixed delivery at the expected week |
| Delivered / Complete | Already-delivered quantity |

Progress quantities for an order cannot exceed its demand. Progress reduces the
remaining raw-material and/or delivery quantities according to its stage.

`CashAlreadyPaid` is reference-only. It is assumed to have already been included
in base cash and must not be added to model cash again.

For progress orders, earliest completion is conservatively left at week 1; the
fixed progress and flow constraints determine the actual feasible week.

## Material and production flow

- Raw material cannot be ordered before `OrderDay`.
- Non-pants raw-material inventory is tracked per order.
- Pants raw-material inventory is pooled by configured pants group.
- Production consumes available raw-material inventory.
- Planned/fixed production-ready quantity must cumulatively cover planned/fixed
  delivery quantity.
- `PipeTime` shifts when newly produced quantity becomes available for delivery.
- There is currently no separate contractor-capacity ceiling by week.

The model does not contain the old explicit `sum(production) == demand`
constraint. Demand fulfillment is enforced through exact delivery, while
inventory balance prevents production from exceeding available raw material.
Pants pooling remains a formulation area to monitor because raw material is
shared across orders in the same group.

## Partial delivery and dispatch minimums

Partial deliveries are allowed. Two configurable minimums apply:

1. Individual delivery minimum for an active order/week.
2. Overall planned delivery minimum for an active dispatch week.

Baseline input values:

- Minimum individual planned delivery: 500 units
- Minimum overall planned delivery: 500 units

If remaining quantity is below a configured minimum, the effective minimum is
capped at the remaining quantity. The default individual minimum, when not
provided, is 25% of median positive order demand capped at the smallest positive
demand. The default overall minimum is 500 units.

## Exact completion binary

Each order selects exactly one completion week `Y[order, week] = 1`.

The cumulative linkage enforces both directions:

- Cumulative delivery must reach demand once cumulative `Y` becomes one.
- Before completion, cumulative delivery must remain below demand by the
  configured completion gap.

For a fully unstarted order, `Y` must also coincide with an active planned
delivery. This prevents an arbitrary completion week after physical completion.

Earliest infeasible `Y` weeks are fixed to zero before solving:

- Non-pants: `OrderDay + RMLead + PipeTime`
- Pants without progress: earliest order day in the pants group plus pants
  `RMLead + PipeTime`
- Existing progress: conservative week 1 lower bound

These are domain reductions, not additional objectives.

## Due dates and lateness

The due-date linkage is:

```text
production completion week + DeliveryTime
    <= Due + Grace + delay
```

- `delay` is nonnegative and measured in weeks.
- An order is linked to the late binary when delay exceeds the 0.5-week
  threshold through a valid horizon-based big-M bound.
- The reporting layer derives On Time, Slight Delay, and Delayed status from the
  final delay value.

## Cash baseline

Payment percentages are configurable in `Clients-Products` and must sum to 1.0
within each customer category.

| Category | Upfront | Immediate after delivery completion | Delayed balance |
| --- | ---: | ---: | ---: |
| Advance | 0.50 | 0.50 | 0.00 |
| Good | 0.30 | 0.60 | 0.10 |
| Bad | 0.10 | 0.60 | 0.30 |

- Upfront cash is included in `Cash_0` with base cash.
- Immediate completion cash is received without payment delay after customer
  delivery completion.
- Only the delayed balance uses the client-specific `PaymentDelay`.
- Delayed balances outside the production horizon are listed in Future Receipts
  with their expected receipt week and are not included in horizon cash.
- Raw-material cost is paid when material is ordered.
- Contractor cost is paid when production quantity is started.
- Cash must remain nonnegative in every period.

The legacy `ValueTable` and `Cash` worksheets are loaded for workbook
compatibility but are not authoritative model inputs. Completion values are
calculated from Orders and the category payment percentages. PendingCash remains
an active external receipt input.

## Conditional borrowing fallback

Borrowing is disabled in the normal model. If Stage 1 has no feasible solution,
the model is rebuilt with one nonnegative variable for every week:

```text
Borrowing[week] >= 0
```

Each draw is added to cash in its corresponding week and any unused balance is
carried through later cash balances. The fallback preserves the service
hierarchy and adds:

```text
Stage 4: minimize sum(Borrowing[week])
```

Stage 4 preserves the Stage 1 weighted delay, Stage 2 weighted late-order
count, and Stage 3 completion result. Therefore, the reported value is the
minimum total financing drawn across the horizon for the selected service and
completion quality, not permission to degrade those objectives merely to
borrow less.

There is currently no interest charge or secondary just-in-time draw objective.
Consequently, different weekly draw patterns can be equivalent when they have
the same minimum total borrowing and satisfy every weekly cash constraint.

The outputs expose both `Borrowing Fallback Activated` and
`Minimum Total Borrowing Required`. Cash and borrowing tables show each weekly
draw and cumulative borrowing. The fallback is intended to turn cash-caused
infeasibility into an actionable funding plan; it does not relax demand,
capacity, progress, or timing constraints.

## Outputs

The command-line model writes JSON and optionally Excel. Current result tables:

- Summary
- Orders Summary
- Flow Summary
- Cash Summary
- Borrowing Summary
- Stage Delivery Summary
- Future Receipts
- Sensitivity Report

Important solver metrics include stage termination status, lower bound, upper
bound, relative gap, completion sum, weighted service metrics, ending cash,
active delivery weeks, elapsed seconds by stage, total hierarchy seconds, and
whether a Stage 3 MIP start was submitted.

Verbose solver logs print elapsed wall-clock seconds beside every finished
stage, the complete solve-hierarchy duration, and total optimization wall time.
For borrowing fallback runs, the initial failed Stage 1 attempt also reports
its elapsed time before the financed model is rebuilt.

## Validation baseline

The current pytest suite contains 39 passing model tests and covers:

- Workbook and percentage validation
- Unique OrderID behavior
- Order-progress transformations
- Earliest completion fixing
- Material, production, delivery, completion, and cash constraints
- Partial-delivery minimums
- Three-stage hierarchy
- Conditional weekly-borrowing fallback and Stage 4 hierarchy
- Optional Stage 3 warm start
- Summary consistency and Excel export
- Build validation against the 64-order baseline workbook

Run:

```powershell
python -m pytest .\nextmv_test\test_main.py -q
```

Expected baseline result:

```text
39 passed
```

## Reproduction command

Run from the repository root:

```powershell
python .\nextmv_test\main.py --output .\normal_run_output.json --include-excel-export --include-flow-summary --solver-time-limit 180 2>&1 | Tee-Object -FilePath .\normal_run_solver.log
```

Do not include `--stage3-warm-start` for the accepted baseline.

Expected benchmark artifacts:

- `normal_run_output.json`
- `normal_run_output.xlsx`
- `normal_run_solver.log`

## Current source hashes

SHA-256 values recorded on 2026-07-23:

```text
nextmv_test/main.py
8D3AB2D1FC1DB771EB0062C498EFC777A9D079595E99839D69A03C52CC90D2EC

nextmv_test/test_main.py
A797D4796D795FBDBB293857222BB5D86CE267A788568115AFAE97A853654991

nextmv_test/new2_clean_data_20_clients.xlsx
3F89B1E0EFDD34911D079EACD20CE9DE0E26FEC9A027F7AB59CF81A516CBAA0E
```

The benchmark output files below are the historical 2026-07-18 accepted
artifacts. They preserve the 747 incumbent reference but were not regenerated
as part of the 2026-07-23 documentation refresh:

```text
normal_run_output.json
A886DF658A2EBDAEABE57B110E9199B97666E62ED8E541E724820FB5BB27EA98

normal_run_solver.log
A2CD46BDD162CA50878267E3A8EC794AC5E7D6ACD44B0A5896806B211166BC2F
```

Any intentional model change should update this document, rerun the model
tests, rerun the normal benchmark, and record the new output hashes and solver
comparison. The Flask application's bundled workbook is a separate application
checkpoint and must not be substituted for this model baseline input.

## Known stress-test reference

`01_low_opening_cash.xlsx` is genuinely infeasible under mandatory full demand:

- Maximum total cash available: Rs 15,870,000
- Mandatory raw-material and contractor cost: Rs 19,614,500
- Aggregate shortfall: Rs 3,744,500

Historical stress-test logs for other cases were produced by older model
versions and must be regenerated before being treated as current benchmarks.
