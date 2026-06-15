# %%
from pathlib import Path
import pandas as pd
import pyomo.environ as pyo
import numpy as np
import nextmv
import json

# %%

def load_excel_data(file_path: Path):
    df=pd.read_excel(file_path,sheet_name="Orders")
    df1=pd.read_excel(file_path,sheet_name="PantGroups")
    df2=pd.read_excel(file_path,sheet_name="PaymentDelay")
    df3=pd.read_excel(file_path,sheet_name="ProductParams")
    df4=pd.read_excel(file_path,sheet_name="PendingCash")
    df5=pd.read_excel(file_path,sheet_name="Cash")
    df6=pd.read_excel(file_path,sheet_name="ValueTable")
    df7=pd.read_excel(file_path,sheet_name="Clients-Products")
    periods = list(range(1, 33))  # horizon can be adjusted
    # clients = ["A", "B", "C", "D", "E", "F", "G"]
    # products = ["shirt", "shorts", "pants", "blazer", "track_tshirt", "track_pants"]
    clients = df7["Clients"].dropna().to_list()
    products = df7["Products"].dropna().to_list()
    Advance_clients = df7["Advance Clients"].dropna().to_list()
    Good_clients= df7["Good Clients"].dropna().to_list()
    Bad_clients= df7["Bad Clients"].dropna().to_list()
    orders = df.set_index(["Client", "Product"])[["Demand", "Value", "OrderDay", "Due", "Grace"]].to_dict(orient="index")
    Client_product={i: [j for j in products if (i, j) in orders] for i in clients}
    payment_delay=df2.set_index("Client")["PaymentDelay"].to_dict()
    Pantgroups=df1.set_index("Client")["PantGroup"].to_dict()
    Pant_groups=df1["PantGroup"].unique().tolist()
    Clientgroups={g:[i for i in Pantgroups if Pantgroups[i]==g] for g in Pant_groups}
    group_pants_pairs = {
        g: [(i, "pants") for i in Clientgroups[g] if (i, "pants") in orders]
        for g in Pant_groups
    }
    ij=[i for i in orders.keys()]
    ipants=[i for i in orders.keys() if i[1]=="pants"]
    inonpants=[i for i in orders.keys() if i[1]!="pants"]
    raw_material_lead=df3.set_index("Product")["RMLead"].to_dict()
    raw_material_cost=df3.set_index("Product")["RMCost"].to_dict()
    contract_cost=df3.set_index("Product")["ContractCost"].to_dict()
    contract_time=df3.set_index("Product")["PipeTime"].to_dict()
    del_time=df3.set_index("Product")["DeliveryTime"].to_dict()
    pending_cash=df4.set_index(["Client","Period"])["PendCash"].to_dict()
    pending_cashschedule = {(i, t): pending_cash.get((i, t), 0.0) for i in clients for t in periods}
    base_cash = df7["base_cash"].dropna().to_list()[0]
    advance_cash=0.5*sum(orders[(i, j)]["Value"] for (i,j) in orders.keys() if i in Advance_clients and j in Client_product[i])
    good_cash=0.3*sum(orders[(i, j)]["Value"] for (i,j) in orders.keys() if i in Good_clients and j in Client_product[i])
    bad_cash=0.1*sum(orders[(i, j)]["Value"] for (i,j) in orders.keys() if i in Bad_clients and j in Client_product[i])
    Cash_0=base_cash+advance_cash+good_cash+bad_cash
    Value_table={(i,j): orders[(i,j)]["Value"]*(0.5 if i in Advance_clients else 0.7 if i in Good_clients else 0.9) for (i,j) in orders.keys()}
    data={
        "periods": periods,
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
        "initial_inventory_nonpants": {ij: 0.0 for ij in inonpants},
        "initial_inventory_pants": {g: 0.0 for g in Pant_groups}
    }
    return data

# %%
def build_model(data):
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
    model.ij = pyo.Set(initialize=data["ij"], dimen=2)
    model.ipants = pyo.Set(initialize=data["ipants"], dimen=2)
    model.inonpants = pyo.Set(initialize=data["inonpants"], dimen=2)
    model.rm_lead = data["raw_material_lead"]
    model.rm_cost = data["raw_material_cost"]
    model.contr_cost = data["contract_cost"]
    model.contr_time = data["contract_time"]
    model.del_time = data["del_time"]
    model.pending_cashschedule = data["pending_cashschedule"]
    model.Cash_0 = data["Cash_0"]
    model.Value_table = data["Value_table"]
    model.initial_inventory_nonpants = data["initial_inventory_nonpants"]
    model.initial_inventory_pants = data["initial_inventory_pants"]
    
    model.O=pyo.Var(model.ij, model.t, domain=pyo.NonNegativeReals)
    model.X=pyo.Var(model.ij, model.t, domain=pyo.NonNegativeReals)
    model.Y=pyo.Var(model.ij, model.t, domain=pyo.Binary)
    model.Deli=pyo.Var(model.ij, model.t, domain=pyo.NonNegativeReals)
    model.Invnp=pyo.Var(model.inonpants, model.t, domain=pyo.NonNegativeReals)
    model.Cash=pyo.Var(model.t, domain=pyo.NonNegativeReals)
    model.Ocash=pyo.Var(model.cl, model.t, domain=pyo.NonNegativeReals)
    model.Invp=pyo.Var(model.pg, model.t, domain=pyo.NonNegativeReals)
    model.lambd=pyo.Var(model.ij, domain=pyo.NonNegativeReals)
    model.Late=pyo.Var(model.ij, domain=pyo.Binary)

    
    model.order_condition=pyo.Constraint(
        model.ij, model.t,
        rule=lambda model, i, j, t: (
            model.O[i,j,t]==0 if t<model.orders[i,j]["OrderDay"] else
            pyo.Constraint.Skip
        ),
    )
    
    
    model.invnonpants=pyo.Constraint(
        model.inonpants, model.t,
        rule=lambda model, i, j, t: (
            model.Invnp[i,j,t]==(model.initial_inventory_nonpants[i,j] if t==1 
                                 else model.Invnp[i,j,t-1])
            + (model.O[i,j,t-model.rm_lead[j]] if (t-model.rm_lead[j])>=1 else 0.0)
            -model.X[i,j,t]
        ),
    )

    model.invpants=pyo.Constraint(
        model.pg, model.t,
        rule=lambda model, g, t: (
            model.Invp[g,t]==(model.initial_inventory_pants[g] if t==1 else model.Invp[g,t-1])
            +sum(model.O[i,j,t-model.rm_lead[j]] if (t-model.rm_lead[j])>=1 else 0.0 
                 for i,j in model.grp_pairs[g])
            -sum(model.X[i,j,t] for i,j in model.grp_pairs[g])
        ),
    )

    model.orderlimit=pyo.Constraint(
        model.ij,
        rule=lambda model, i, j: (
            sum(model.O[i,j,t] for t in model.t)==model.orders[i,j]["Demand"]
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
        rule=lambda model, i, j, t: (
            sum(model.X[i,j,tau] for tau in model.t if tau<=(t-model.contr_time[j]))
            >=sum(model.Deli[i,j,tau] for tau in model.t if tau<=t)
        ),
    )

    model.deliverylimit=pyo.Constraint(
        model.ij,
        rule=lambda model, i, j: (
            sum(model.Deli[i,j,t] for t in model.t)==model.orders[i,j]["Demand"]
        ),
    )

    model.delivery_time_linkage=pyo.Constraint(
        model.ij, model.t,
        rule=lambda model, i,j,t: (
            sum(model.Deli[i,j,tau] for tau in model.t if tau<=t)
            >=(model.orders[i,j]['Demand']*model.Y[i,j,t])
        ),
    )

    model.yij_summation=pyo.Constraint(
        model.ij,
        rule=lambda model, i, j: (
            sum(model.Y[i,j,t] for t in model.t)==1
        ),
    )

    model.duedate_linkage=pyo.Constraint(
        model.ij,
        rule=lambda model, i, j: (
            (sum(t*model.Y[i,j,t] for t in model.t) + model.del_time[j])
            <= (model.orders[i,j]["Due"] + model.orders[i,j]["Grace"] + model.lambd[i,j])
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
        rule=lambda model, i, j: (
            model.lambd[i,j] <= delay_threshold + delay_big_m * model.Late[i,j]
        ),
    )

    model.cash_flow=pyo.Constraint(
        model.t,
        rule=lambda model, t: (
            model.Cash[t]==sum(model.pending_cashschedule[i,t] for i in model.cl)
            + sum(model.Ocash[i,t] for i in model.cl) 
            + (model.Cash_0 if t==1 else model.Cash[t-1]) 
            - sum(model.O[i,j,t]*model.rm_cost[j] for i,j in model.ij)
            -sum(model.X[i,j,t]*model.contr_cost[j] for i,j in model.ij)
        ),
    )

    model.cash_feasibility=pyo.Constraint(
        model.t,
        rule=lambda model, t:(
        sum(model.rm_cost[j]*model.O[i,j,t] for i,j in model.ij)
        + sum(model.contr_cost[j]*model.X[i,j,t] for i,j in model.ij)
        <= (model.Cash_0 if t==1 else model.Cash[t-1]) 
        + sum(model.Ocash[i,t] for i in model.cl) 
        + sum(model.pending_cashschedule[i,t] for i in model.cl)
        ),
    )

    # model.order_cash_linkage=pyo.Constraint(
    #     model.cl, model.t,
    #     rule=lambda model, i, t: (
    #         model.Ocash[i , t]==sum(model.Value_table[i,j]*model.Y[i,j,t-model.del_time[j]-model.payment_delay[i]] 
    #         for j in model.Client_product[i] 
    #         if (t-model.del_time[j]-model.payment_delay[i])>=1)
    #     ),
    # )

    model.order_cash_linkage=pyo.Constraint(
        model.cl, model.t,
        rule=lambda model, i, t: (
            model.Ocash[i , t]==sum(model.Value_table[i,j]*model.Y[i,j,t-model.del_time[j]] 
            for j in model.Client_product[i] 
            if (t-model.del_time[j])>=1)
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
    pending_cashschedule = data["pending_cashschedule"]

    summary_df= pd.DataFrame(
        [
            {
                "Stage": stage,
                "Status": stage_statuses[stage],
                "Total Delay": sum(pyo.value(model.lambd[i, j]) for i, j in ij),
                "Completion Time": sum(t*pyo.value(model.Y[i, j, t]) for i, j in ij for t in periods),
                "Cash T": pyo.value(model.Cash[max(periods)]),
            }
            for stage, model in stage_models.items()
        ]
    )

    order_df= pd.DataFrame(
        [
            {
                "Client": i,
                "Product": j,
                "Due": orders[(i, j)]["Due"],
                "Grace": orders[(i, j)]["Grace"],
                "Stage1 Delay": pyo.value(stage_models["Stage 1"].lambd[i, j]),
                "Stage2 Delay": pyo.value(stage_models["Stage 2"].lambd[i, j]),
                "Stage3 Delay": pyo.value(stage_models["Stage 3"].lambd[i, j]),
                "Stage1 Completion": sum(t * pyo.value(stage_models["Stage 1"].Y[i, j, t]) for t in periods),
                "Stage2 Completion": sum(t * pyo.value(stage_models["Stage 2"].Y[i, j, t]) for t in periods),
                "Stage3 Completion": sum(t * pyo.value(stage_models["Stage 3"].Y[i, j, t]) for t in periods),
                "Stage1 Delivery": next((t for t in periods if pyo.value(stage_models["Stage 1"].Y[i, j, t]) > 0.5), None) + del_time[j],
                "Stage2 Delivery": next((t for t in periods if pyo.value(stage_models["Stage 2"].Y[i, j, t]) > 0.5), None) + del_time[j],
                "Stage3 Delivery": next((t for t in periods if pyo.value(stage_models["Stage 3"].Y[i, j, t]) > 0.5), None) + del_time[j],
            }
            for i, j in ij
        ]   
    )

    flow_df = pd.DataFrame(
        [
            {
                "Client": i,
                "Product": j,
                "Period": t,
                "Ordered Quantity": pyo.value(stage_models["Stage 3"].O[i, j, t]),
                "Production Quantity": pyo.value(stage_models["Stage 3"].X[i, j, t]),
                "Delivered_Quantity": pyo.value(stage_models["Stage 3"].Deli[i, j, t]),
                "Production Completion Day": pyo.value(stage_models["Stage 3"].Y[i, j, t]),
            }
            for i, j in ij
            for t in periods
        ]
    )

    
    cash_df = pd.DataFrame(
        [
            {
                "Period": t,
                "Cash": pyo.value(stage_models["Stage 3"].Cash[t]),
                "PendCash": sum(pending_cashschedule[(i, t)] for i in clients),
                "OrderCash": sum(pyo.value(stage_models["Stage 3"].Ocash[i, t]) for i in clients),
            }
            for t in periods
        ]
    )
    
    sensitivity_df = build_sensitivity_report_df()


    return {
        "Summary": summary_df,
        "Orders Summary": order_df,
        "Flow Summary": flow_df,
        "Cash Summary": cash_df,
        "Sensitivity Report": sensitivity_df
    }


def write_excel_solution( file_path: str, tables: dict):
    with pd.ExcelWriter(file_path, engine="openpyxl") as writer:
        tables["Summary"].to_excel(writer, sheet_name="Summary", index=False)
        tables["Orders Summary"].to_excel(writer, sheet_name="Order_Summary", index=False)
        tables["Flow Summary"].to_excel(writer, sheet_name="Flow_Summary", index=False)
        tables["Cash Summary"].to_excel(writer, sheet_name="Cash_Summary", index=False)
        tables["Sensitivity Report"].to_excel(writer, sheet_name="Sensitivity_Report", index=False)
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
    #             "Stage3Delay": pyo.value(stage_models["Stage 3"].lambd[i, j]),
    #             "Stage1Delivery": next((t for t in periods if pyo.value(stage_models["Stage 1"].Y[i, j, t]) > 0.5), None) + del_time[j],
    #             "Stage2Delivery": next((t for t in periods if pyo.value(stage_models["Stage 2"].Y[i, j, t]) > 0.5), None) + del_time[j],
    #             #"Stage3Completion": next((t for t in periods if pyo.value(stage_models["Stage 3"].Y[i, j, t]) > 0.5), None),
    #             "Stage3Delivery": next((t for t in periods if pyo.value(stage_models["Stage 3"].Y[i, j, t]) > 0.5), None) + del_time[j],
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
    #             "O_ijt": pyo.value(stage_models["Stage 3"].O[i, j, t]),
    #             "x_ijt": pyo.value(stage_models["Stage 3"].X[i, j, t]),
    #             "deliv_ijt": pyo.value(stage_models["Stage 3"].Deli[i, j, t]),
    #             "y_ijt": pyo.value(stage_models["Stage 3"].Y[i, j, t]),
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
    #             "Cash": pyo.value(stage_models["Stage 3"].Cash[t]),
    #             "PendCash": sum(pending_cashschedule[(i, t)] for i in clients),
    #             "OrderCash": sum(pyo.value(stage_models["Stage 3"].Ocash[i, t]) for i in clients),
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
            #     flow_df.to_excel(writer, sheet_name="Stage3Flows", index=False)
            #     cash_df.to_excel(writer, sheet_name="Stage3Cash", index=False)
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
    print("1. Stage 1 total lambda.")
    print("2. Stage 2 completion sum.")
    print("3. Stage 3 Cash_T.")
    print("4. Order-level completion changes and cash-utilization shifts.")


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
            {"Section": "Track outputs", "Item": "Stage 1 total lambda", "Notes": "Primary lateness measure."},
            {"Section": "Track outputs", "Item": "Stage 2 completion sum", "Notes": "Measures tie-break improvement in completion timing."},
            {"Section": "Track outputs", "Item": "Stage 3 Cash_T", "Notes": "Final cash objective."},
            {"Section": "Track outputs", "Item": "Order-level completion and cash-use shifts", "Notes": "Use for operational interpretation."},
        ]
    )
def main() -> None:
    #base_dir = Path(__file__).resolve().parent
    #base_dir = Path.cwd()
    base_dir= Path(__file__).resolve().parent

    options= nextmv.Options(
        nextmv.Option(
            "include_flow_summary",
            bool,
            False,
            "Include period-level stage 3 flow rows in solution output.",
            required=False,
        ),
        nextmv.Option(
            "include_excel_export",
            bool,
            False,
            "Export results to Excel.",
            required=False,
        ),
    )
    
    input_file= base_dir / "input.json"
    # if input_file.exists():
    #     with open(input_file, "r") as f:
    #         input_payload= json.load(f)
        
        
    #     input_data= nextmv.Input(data= input_payload,
    #                              options=options)
    # else:
    #     input_data= nextmv.load(options=options)
    
    cloud_input_file = base_dir / "input" / "input.json"

    if input_file.is_file():
        with open(input_file, "r") as f:
            input_payload = json.load(f)

    elif cloud_input_file.is_file():
        with open(cloud_input_file, "r") as f:
            input_payload = json.load(f)

    else:
        input_payload = {}

    input_data = nextmv.Input(
        data=input_payload,
        options=options,
    )


    include_flow_summary= input_data.data.get("include_flow_summary",
                                              input_data.options.include_flow_summary,
                                              )
    include_excel_export= input_data.data.get("include_excel_export",
                                              input_data.options.include_excel_export,
                                              )
    
    
    #input_data= nextmv.load(options=options) only for cloud version
    
    output_file = base_dir / "first_case_stude_results.xlsx"
    data = load_excel_data(base_dir / "new2_clean_data_20_clients.xlsx")

    periods = data["periods"]
    ij = data["ij"]

    solver = pyo.SolverFactory("highs")
    #completion_tiebreak_weight = 1.0 / (len(ij) * max(periods) + 1)
    print("Starting Stage 1")
    stage1_model = build_model(data)
    stage1_model.objective = pyo.Objective(
        expr=sum(stage1_model.lambd[i, j] for i, j in ij),
        sense=pyo.minimize,
    )

    stage1_results = solver.solve(stage1_model)
    print("Finished Stage 1:", stage1_results.solver.termination_condition)

    stage1_lambda = sum(pyo.value(stage1_model.lambd[i, j]) for i, j in ij)
    stage1_completion = sum(
        t * pyo.value(stage1_model.Y[i, j, t]) for i, j in ij for t in periods
    )
    #stage1_late_count = sum(pyo.value(stage1_model.Late[i, j]) for i, j in ij)
    # print("Stage 1 status:", stage1_results.solver.termination_condition)
    # print("Stage 1 total delay:", stage1_lambda)
    # print("Stage 1 completion sum:", stage1_completion)
    # print(f"Stage 1 Cash_T: {pyo.value(stage1_model.Cash[max(periods)]):.4f}")

    print("Starting Stage 2")
    stage2_model = build_model(data)
    stage2_model.keep_lambda = pyo.Constraint(
        expr=sum(stage2_model.lambd[i, j] for i, j in ij) <= stage1_lambda + 1e-6
    )

    # stage2_model.all_lambda = pyo.Constraint(
    #     stage2_model.ij,
    #     rule=lambda model, i, j: (
    #         model.lambd[i, j] <= pyo.value(stage1_model.lambd[i, j]) + 1e-6
    #     ),
    # )

    # stage2_model.keep_completion = pyo.Constraint(
    #     expr=sum(t * stage2_model.Y[i, j, t] for i, j in ij for t in periods) <= stage1_completion + 1e-6
    # )
    # stage2_model.keep_late_count = pyo.Constraint(
    #     expr=sum(stage2_model.Late[i, j] for i, j in ij) <= stage1_late_count + 1e-6
    # )
    # Previous Stage 2 objective: minimize completion time while preserving Stage 1 delay.
    # stage2_model.objective = pyo.Objective(
    #     expr=sum(t * stage2_model.Y[i, j, t] for i, j in ij for t in periods),
    #     sense=pyo.minimize,
    # )
    completion_tiebreak_weight = 1.0 / (len(ij) * max(periods) + 1)
    stage2_model.objective = pyo.Objective(
        expr=(
            sum(stage2_model.Late[i, j] for i, j in ij)
            # + completion_tiebreak_weight
            #*sum(t * stage2_model.Y[i, j, t] for i, j in ij for t in periods)
        ),
        sense=pyo.minimize,
    )

    # stage2_model.objective = pyo.Objective(
    #     expr=sum(stage2_model.lambd[i, j] for i, j in ij),
    #     sense=pyo.minimize,
    # )
    stage2_results = solver.solve(stage2_model)
    print("Finished Stage 2:", stage2_results.solver.termination_condition)

    stage2_lambda = sum(pyo.value(stage2_model.lambd[i, j]) for i, j in ij)
    stage2_late_count = sum(pyo.value(stage2_model.Late[i, j]) for i, j in ij)
    stage2_completion = sum(
        t * pyo.value(stage2_model.Y[i, j, t]) for i, j in ij for t in periods
    )
            # print("Stage 2 status:", stage2_results.solver.termination_condition)
            # print("Stage 2 total delay:", stage2_lambda)
            # print("Stage 2 completion sum:", stage2_completion)
            # print(f"Stage 2 Cash_T: {pyo.value(stage2_model.Cash[max(periods)]):.4f}")

    print("Starting Stage 3")
    stage3_model = build_model(data)
    stage3_model.keep_lambda = pyo.Constraint(
        expr=sum(stage3_model.lambd[i, j] for i, j in ij) <= stage1_lambda + 1e-6
    )
    # stage3_model.all_lambda = pyo.Constraint(
    #     stage3_model.ij,
    #     rule=lambda model, i, j: (
    #     model.lambd[i, j] <= pyo.value(stage1_model.lambd[i, j]) + 1e-6
    #     ),
    # )

    stage3_model.keep_late_count = pyo.Constraint(
        expr=sum(stage3_model.Late[i, j] for i, j in ij) <= stage2_late_count + 1e-6
    )
    # stage3_model.keep_completion = pyo.Constraint(
    #     expr=sum(t * stage3_model.Y[i, j, t] for i, j in ij for t in periods) <= stage1_completion + 1e-6
    # )

    # stage3_model.objective = pyo.Objective(
    #     expr=sum(stage3_model.Late[i, j] for i, j in ij),
    #     sense=pyo.minimize,
    # )

    stage3_model.objective= pyo.Objective(
        expr=stage3_model.Cash[max(periods)],
        sense=pyo.maximize,
    )
    stage3_results = solver.solve(stage3_model)
    print("Finished Stage 3:", stage3_results.solver.termination_condition)

    stage3_lambda = sum(pyo.value(stage3_model.lambd[i, j]) for i, j in ij)
    stage3_completion = sum(
        t * pyo.value(stage3_model.Y[i, j, t]) for i, j in ij for t in periods
    )

    # summary= {
    #     "Stage 1": {
    #         "status": str(stage1_results.solver.termination_condition),
    #         "Total Delay": float(stage1_lambda),
    #         "Completion Sum": float(stage1_completion),
    #         "Cash T": float(pyo.value(stage1_model.Cash[max(periods)]))
    #     },
    #     "Stage 2": {
    #         "status": str(stage2_results.solver.termination_condition),
    #         "Total Delay": float(stage2_lambda),
    #         "Completion Sum": float(stage2_completion),
    #         "Cash T": float(pyo.value(stage2_model.Cash[max(periods)]))
    #     },
    #     "Stage 3": {
    #         "status": str(stage3_results.solver.termination_condition),
    #         "Total Delay": float(stage3_lambda),
    #         "Completion Sum": float(stage3_completion),
    #         "Cash T": float(pyo.value(stage3_model.Cash[max(periods)]))
    #     }
    # }

    stage_models= {
        "Stage 1": stage1_model,
        "Stage 2": stage2_model,
        "Stage 3": stage3_model,
    }

    stage_statuses= {
        "Stage 1": str(stage1_results.solver.termination_condition),
        "Stage 2": str(stage2_results.solver.termination_condition),
        "Stage 3": str(stage3_results.solver.termination_condition),
    }

    tables= model_summary(data, stage_models, stage_statuses)
    
    solution= {
        "Summary": tables["Summary"].to_dict(orient="records"),
        "Orders Summary": tables["Orders Summary"].to_dict(orient="records"),
        #"Flow Summary": tables["Flow Summary"].to_dict(orient="records"),
        "Cash Summary": tables["Cash Summary"].to_dict(orient="records"),
        "Sensitivity Report": tables["Sensitivity Report"].to_dict(orient="records"),
    }

    if include_flow_summary:
        solution["Flow Summary"]= tables["Flow Summary"].to_dict(orient="records")

    statistics= nextmv.Statistics(
        result= nextmv.ResultStatistics(
            value= float(pyo.value(stage_models["Stage 3"].Cash[max(periods)])),
            custom= {
                "Stage 1 Total Delay": float(stage1_lambda),
                "Stage 1 Completion Sum": float(stage1_completion),
                "Stage 1 Cash_T": float(pyo.value(stage1_model.Cash[max(periods)])),
                "Stage 2 Total Delay": float(stage2_lambda),
                "Stage 2 Completion Sum": float(stage2_completion),
                "Stage 2 Cash_T": float(pyo.value(stage2_model.Cash[max(periods)])),
                "Stage 3 Total Delay": float(stage3_lambda),
                "Stage 3 Completion Sum": float(stage3_completion),
                "Stage 3 Cash_T": float(pyo.value(stage3_model.Cash[max(periods)])),
                "Total Orders": len(ij),
                "Time Periods": len(periods),
                "Stage 1 Total Orders Not Satisfied": len([pair for pair in ij if pyo.value(stage_models["Stage 1"].lambd[pair])>0.5]),
                "Stage 2 Total Orders Not Satisfied": len([pair for pair in ij if pyo.value(stage_models["Stage 2"].lambd[pair])>0.5]),
                "Stage 3 Total Orders Not Satisfied": len([pair for pair in ij if pyo.value(stage_models["Stage 3"].lambd[pair])>0.5]),
            }
        )
    )

    #print(summary)
    #print(json.dumps(solution, indent=2))
    solution_files= [
        nextmv.json_solution_file(
            "solution",
            solution,
            json_configurations={"indent": 2},
        )
    ]
    if include_excel_export:
        solution_files.append(
            nextmv.SolutionFile(
                name="first_case_stude_results.xlsx",
                data=tables,
                writer=write_excel_solution,
            )
        )

    output= nextmv.Output(
        output_format=nextmv.OutputFormat.MULTI_FILE,
        #solution=solution,
        statistics=statistics,
        solution_files=solution_files,
    )
    
    #nextmv.write(output, path= "output")
    nextmv.write(output)
    
    # if include_excel_export:
    #     exported_file = export_results(
    #         # data,
    #         # stage_models,
    #         # stage_statuses,
    #         tables,
    #         output_file,
    #     )

    #tables= model_summary(data, stage_models, stage_statuses)
    #print(f"Results exported to {exported_file}")
    #print_sensitivity_report()


# %%
if __name__ == "__main__":
    main()





