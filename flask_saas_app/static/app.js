const state = {
  charts: {},
  data: null,
  view: null,
  workbook: null,
  selectedSheet: "Orders",
  selectedRow: null,
  selectedOrder: "",
  page: "dashboard",
  pendingConfirmations: {},
  confirmedSignatures: {},
  dismissedSuggestions: {},
  runId: "",
};

const stageColors = {
  "Raw Material Ordered": "#7c3aed",
  "Raw Material Available": "#0891b2",
  "In Production": "#2563eb",
  "Dispatched": "#16a34a",
  "Delivered": "#0f172a",
  "Material Ordered": "#7c3aed",
  "Raw Material Arrival": "#0891b2",
  "Production Start": "#2563eb",
  "Production Ready": "#0f766e",
  "Dispatch / Delivery": "#16a34a",
  "Customer Delivery Complete": "#0f172a",
};

const currentStageOptions = [
  "Not Started",
  "Raw Material Ordered",
  "Raw Material Available",
  "In Production",
  "Production Ready",
  "Dispatched",
  "Delivered",
];

const statusColors = {
  "On Time": "#16a34a",
  "Slight Delay": "#f59e0b",
  "Delayed": "#dc2626",
};

const kpiPresentation = [
  { valueId: "kpiDelay", className: "kpi-delay", icon: "clock-3", badgeId: "kpiDelayState", badge: "On target" },
  { valueId: "kpiCash", className: "kpi-cash", icon: "wallet-cards", badge: "At horizon" },
  { valueId: "kpiOrders", className: "kpi-orders", icon: "package-check", badgeId: "kpiCompletionRate", badge: "0%" },
  { valueId: "kpiAvgDelay", className: "kpi-average", icon: "gauge", badge: "Lower is better" },
  { valueId: "kpiCashOut", className: "kpi-outflow", icon: "arrow-down-up", badge: "Weekly peak" },
  { valueId: "kpiBorrowing", className: "kpi-funding", icon: "landmark", badgeId: "kpiFundingState", badge: "Self-funded" },
];

function enhanceKpiCards() {
  kpiPresentation.forEach((item) => {
    const value = document.getElementById(item.valueId);
    const card = value?.closest(".kpi");
    if (!card || card.dataset.enhanced === "true") return;
    card.dataset.enhanced = "true";
    card.classList.add(item.className);
    const icon = card.querySelector(".icon");
    if (icon) icon.innerHTML = `<i data-lucide="${item.icon}" aria-hidden="true"></i>`;
    const label = card.querySelector(":scope > span");
    if (label) label.classList.add("kpi-label");
    const meta = card.querySelector(":scope > small");
    const footer = document.createElement("div");
    footer.className = "kpi-foot";
    if (meta) {
      meta.classList.add("kpi-meta");
      footer.appendChild(meta);
    }
    const badge = document.createElement("span");
    badge.className = "kpi-pill";
    badge.textContent = item.badge;
    if (item.badgeId) badge.id = item.badgeId;
    footer.appendChild(badge);
    card.appendChild(footer);
  });
  if (window.lucide) window.lucide.createIcons({ attrs: { "stroke-width": 2 } });
}

function money(value) {
  const number = Number(value || 0);
  if (Math.abs(number) >= 10000000) return `Rs ${(number / 10000000).toFixed(2)} Cr`;
  if (Math.abs(number) >= 100000) return `Rs ${(number / 100000).toFixed(2)} L`;
  return `Rs ${number.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
}

function num(value, digits = 0) {
  return Number(value || 0).toLocaleString("en-IN", {
    maximumFractionDigits: digits,
    minimumFractionDigits: digits,
  });
}

function cssName(value) {
  return String(value || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function destroyChart(id) {
  if (state.charts[id]) state.charts[id].destroy();
  delete state.charts[id];
}

function chart(id, config) {
  destroyChart(id);
  state.charts[id] = new Chart(document.getElementById(id), config);
}

function setStatus(message, type = "ready") {
  const el = document.getElementById("runStatus");
  el.textContent = message;
  el.style.background = type === "error" ? "#fef2f2" : type === "running" ? "#eff6ff" : "#ecfdf5";
  el.style.borderColor = type === "error" ? "#fecaca" : type === "running" ? "#bfdbfe" : "#bbf7d0";
  el.style.color = type === "error" ? "#991b1b" : type === "running" ? "#1d4ed8" : "#12613b";
}

function table(containerId, rows, columns, rowClassFn = null, onRowClick = null) {
  const container = document.getElementById(containerId);
  if (!rows || rows.length === 0) {
    container.innerHTML = '<div class="empty">No data available.</div>';
    return;
  }
  container.innerHTML = [
    "<table>",
    "<thead><tr>",
    ...columns.map((column) => `<th>${column.label}</th>`),
    "</tr></thead><tbody>",
    ...rows.map((row, index) => {
      const cls = rowClassFn ? rowClassFn(row) : "";
      const attrs = onRowClick ? `data-row-index="${index}"` : "";
      return `<tr class="${cls}" ${attrs}>${columns.map((column) => `<td>${column.format ? column.format(row[column.key], row) : row[column.key] ?? ""}</td>`).join("")}</tr>`;
    }),
    "</tbody></table>",
  ].join("");
  if (onRowClick) {
    container.querySelectorAll("tbody tr").forEach((tr) => {
      tr.addEventListener("click", () => onRowClick(rows[Number(tr.dataset.rowIndex)]));
    });
  }
}

function workbookSheet(name) {
  return state.workbook?.sheets?.[name];
}

function setWorkbook(workbook) {
  state.workbook = workbook;
  state.data = null;
  state.runId = "";
  if (Number.isFinite(Number(workbook.openingCash))) {
    document.getElementById("openingCash").value = Number(workbook.openingCash);
  }
  if (Number.isFinite(Number(workbook.planningHorizon))) {
    document.getElementById("planningHorizon").value = Number(workbook.planningHorizon);
  }
  const exportButton = document.getElementById("exportExcelBtn");
  if (exportButton) exportButton.disabled = true;
  state.pendingConfirmations = {};
  state.confirmedSignatures = {};
  state.dismissedSuggestions = {};
  state.selectedRow = null;
  renderSheetSelector();
  renderInputEditor();
  updateInputStatus();
  updatePlanningHorizonHint();
}

function requiredPlanningHorizon() {
  const dueGrace = rowsFor("Orders").map((row) => Number(row.Due || 0) + Number(row.Grace || 0));
  const progressPeriods = rowsFor("OrderProgress").map((row) => Number(row.ExpectedAvailablePeriod || 0));
  return Math.max(1, ...dueGrace, ...progressPeriods);
}

function updatePlanningHorizonHint() {
  const input = document.getElementById("planningHorizon");
  const hint = document.getElementById("defaultHint");
  if (!input || !hint || !state.workbook) return true;
  const required = requiredPlanningHorizon();
  const selected = Number(input.value || 0);
  const valid = Number.isInteger(selected) && selected >= required;
  hint.classList.toggle("horizon-warning", !valid);
  hint.textContent = valid
    ? `Minimum from Due + Grace and progress: ${required} weeks.`
    : `Selected horizon is too short. Due + Grace or progress requires at least ${required} weeks; use ${required} or more.`;
  return valid;
}

function rowKey(sheetName = state.selectedSheet, rowIndex = state.selectedRow) {
  return `${sheetName}:${rowIndex}`;
}

function rowSignature(row) {
  return JSON.stringify(row || {});
}

function markRowPending(sheetName, rowIndex) {
  if (rowIndex === null || rowIndex === undefined) return;
  const sheet = workbookSheet(sheetName);
  const row = sheet?.rows?.[rowIndex];
  if (!row) return;
  const key = rowKey(sheetName, rowIndex);
  state.pendingConfirmations[key] = {
    sheet: sheetName,
    rowIndex,
    signature: rowSignature(row),
  };
  delete state.confirmedSignatures[key];
  const exportButton = document.getElementById("exportExcelBtn");
  if (exportButton) exportButton.disabled = true;
  updateInputStatus();
  updatePlanningHorizonHint();
}

function confirmSelectedRow() {
  const validation = selectedRowValidation();
  const missingRelated = validation.relatedChecks.filter((check) => !check.ok);
  if (!validation.row || validation.primaryIssues.length || missingRelated.length) {
    setStatus("Complete red required fields, add linked rows, or mark them not needed before confirming.", "error");
    renderRelatedValues();
    return;
  }
  confirmRowReference(state.selectedSheet, state.selectedRow);
  relatedRowReferences(validation).forEach((ref) => confirmRowReference(ref.sheet, ref.rowIndex));
  setStatus("Input and linked review values confirmed. You can run once all pending rows are confirmed.", "ready");
  renderInputEditor();
  renderRelatedValues();
  updateInputStatus();
}

function confirmRowReference(sheetName, rowIndex) {
  const sheet = workbookSheet(sheetName);
  const row = sheet?.rows?.[rowIndex];
  if (!row) return;
  const key = rowKey(sheetName, rowIndex);
  state.confirmedSignatures[key] = rowSignature(row);
  delete state.pendingConfirmations[key];
}

function pendingConfirmationList() {
  return Object.values(state.pendingConfirmations).filter((item) => {
    const row = workbookSheet(item.sheet)?.rows?.[item.rowIndex];
    return row && rowSignature(row) !== state.confirmedSignatures[rowKey(item.sheet, item.rowIndex)];
  });
}

function updateInputStatus() {
  const pending = pendingConfirmationList().length;
  const button = document.getElementById("runBtn");
  if (button) button.textContent = pending ? `Confirm ${pending} input row${pending === 1 ? "" : "s"} before run` : "Run Optimization";
}

function renderSheetSelector() {
  const selector = document.getElementById("sheetSelector");
  if (!selector || !state.workbook) return;
  selector.innerHTML = Object.keys(state.workbook.sheets)
    .map((sheet) => `<option value="${sheet}" ${sheet === state.selectedSheet ? "selected" : ""}>${sheet}</option>`)
    .join("");
}

function renderInputEditor() {
  const container = document.getElementById("inputEditor");
  if (!container || !state.workbook) return;
  const sheet = workbookSheet(state.selectedSheet);
  if (!sheet) {
    container.innerHTML = '<div class="empty">No sheet selected.</div>';
    return;
  }
  const rows = sheet.rows || [];
  const columns = sheet.columns || [];
  const html = [
    "<table>",
    "<thead><tr><th>#</th>",
    ...columns.map((column) => `<th>${column}</th>`),
    "</tr></thead><tbody>",
    ...rows.map((row, rowIndex) => `
      <tr data-row-index="${rowIndex}" class="${state.selectedRow === rowIndex ? "selected-row" : ""} ${state.pendingConfirmations[rowKey(state.selectedSheet, rowIndex)] ? "needs-confirmation-row" : ""}">
        <td>${rowIndex + 1}</td>
        ${columns.map((column) => `<td>${inputCellEditor(state.selectedSheet, rowIndex, column, row[column])}</td>`).join("")}
      </tr>`),
    "</tbody></table>",
  ].join("");
  container.innerHTML = html;
  container.querySelectorAll("tbody tr").forEach((tr) => {
    tr.addEventListener("click", () => {
      state.selectedRow = Number(tr.dataset.rowIndex);
      renderInputEditor();
      renderRelatedValues();
    });
  });
  container.querySelectorAll("input, select").forEach((input) => {
    input.addEventListener("click", (event) => event.stopPropagation());
    input.addEventListener("focus", () => {
      state.selectedRow = Number(input.dataset.row);
      renderRelatedValues();
    });
    input.addEventListener(input.tagName === "SELECT" ? "change" : "input", () => {
      const row = Number(input.dataset.row);
      const column = input.dataset.column;
      sheet.rows[row][column] = input.value;
      markRowPending(state.selectedSheet, row);
      renderRelatedValues();
    });
  });
  renderRelatedValues();
}

function inputCellEditor(sheetName, rowIndex, column, value) {
  const dataset = `data-row="${rowIndex}" data-column="${escapeHtml(column)}"`;
  if (sheetName === "OrderProgress" && column === "CurrentStage") {
    return `<select ${dataset}>${currentStageOptions.map((option) => `<option value="${escapeHtml(option)}" ${String(value || "Not Started") === option ? "selected" : ""}>${escapeHtml(option)}</option>`).join("")}</select>`;
  }
  return `<input ${dataset} value="${escapeHtml(value)}" placeholder="Enter ${escapeHtml(column)}">`;
}

function addInputRow() {
  const sheet = workbookSheet(state.selectedSheet);
  if (!sheet) return;
  sheet.rows.push({ ...(sheet.defaultRow || Object.fromEntries(sheet.columns.map((column) => [column, ""]))) });
  state.selectedRow = sheet.rows.length - 1;
  markRowPending(state.selectedSheet, state.selectedRow);
  renderInputEditor();
}

function deleteInputRow() {
  const sheet = workbookSheet(state.selectedSheet);
  if (!sheet || state.selectedRow === null) return;
  const deletedIndex = state.selectedRow;
  sheet.rows.splice(state.selectedRow, 1);
  reindexConfirmationState(state.selectedSheet, deletedIndex);
  state.selectedRow = null;
  renderInputEditor();
  updateInputStatus();
}

function reindexConfirmationState(sheetName, deletedIndex) {
  const nextPending = {};
  Object.values(state.pendingConfirmations).forEach((item) => {
    if (item.sheet !== sheetName) {
      nextPending[rowKey(item.sheet, item.rowIndex)] = item;
      return;
    }
    if (item.rowIndex < deletedIndex) {
      nextPending[rowKey(item.sheet, item.rowIndex)] = item;
    } else if (item.rowIndex > deletedIndex) {
      const shifted = { ...item, rowIndex: item.rowIndex - 1 };
      nextPending[rowKey(shifted.sheet, shifted.rowIndex)] = shifted;
    }
  });
  const nextConfirmed = {};
  Object.entries(state.confirmedSignatures).forEach(([key, value]) => {
    const [sheet, rowText] = key.split(":");
    const index = Number(rowText);
    if (sheet !== sheetName) {
      nextConfirmed[key] = value;
    } else if (index < deletedIndex) {
      nextConfirmed[key] = value;
    } else if (index > deletedIndex) {
      nextConfirmed[rowKey(sheet, index - 1)] = value;
    }
  });
  state.pendingConfirmations = nextPending;
  state.confirmedSignatures = nextConfirmed;
}

function workbookRowIndex(sheetName, row) {
  return rowsFor(sheetName).indexOf(row);
}

function suggestionKey(label) {
  return `${rowKey()}:${label}`;
}

function dismissSuggestion(label) {
  state.dismissedSuggestions[suggestionKey(label)] = true;
  renderRelatedValues();
}

function addSuggestedRow(sheetName, row) {
  const sheet = workbookSheet(sheetName);
  if (!sheet) return;
  const nextRow = { ...(sheet.defaultRow || {}), ...row };
  sheet.rows.push(nextRow);
  markRowPending(sheetName, sheet.rows.length - 1);
  if (state.selectedSheet === sheetName) renderInputEditor();
  renderRelatedValues();
}

function updateReviewCell(sheetName, rowIndex, column, value) {
  const sheet = workbookSheet(sheetName);
  if (!sheet?.rows?.[rowIndex]) return;
  sheet.rows[rowIndex][column] = value;
  markRowPending(sheetName, rowIndex);
  if (state.selectedSheet === sheetName) renderInputEditor();
  renderRelatedValues();
}

function deleteReviewRow(sheetName, rowIndex) {
  const sheet = workbookSheet(sheetName);
  if (!sheet?.rows?.[rowIndex]) return;
  sheet.rows.splice(rowIndex, 1);
  reindexConfirmationState(sheetName, rowIndex);
  if (state.selectedSheet === sheetName) {
    state.selectedRow = Math.min(state.selectedRow ?? 0, sheet.rows.length - 1);
    if (state.selectedRow < 0) state.selectedRow = null;
    renderInputEditor();
  }
  renderRelatedValues();
  updateInputStatus();
}

function rowsFor(sheetName) {
  return workbookSheet(sheetName)?.rows || [];
}

function selectedRowValidation() {
  const sheet = workbookSheet(state.selectedSheet);
  const row = sheet?.rows?.[state.selectedRow] || null;
  if (!row) return { row: null, client: "", product: "", orderKey: "", primaryIssues: [], relatedChecks: [] };
  if (state.selectedSheet === "Clients-Products") {
    const filledFields = Object.entries(row)
      .filter(([, value]) => value !== undefined && value !== null && String(value).trim() !== "")
      .map(([field, value]) => ({ field, value }));
    return {
      row,
      independentColumns: true,
      filledFields,
      orderId: "",
      client: "",
      product: "",
      orderKey: "",
      primaryIssues: filledFields.length ? [] : ["At least one column value"],
      relatedChecks: [],
    };
  }

  const orderId = row.OrderID || "";
  const client = row.Client || row["Advance Clients"] || row["Good Clients"] || row["Bad Clients"] || row.Clients || "";
  const product = row.Product || row.Products || "";
  const orderKey = orderId || (client && product ? `${client}-${product}` : "");
  const requiredBySheet = {
    "Orders": ["OrderID", "Client", "Product", "Demand", "Value", "OrderDay", "Due", "Grace"],
    "PantGroups": ["Client", "PantGroup"],
    "PaymentDelay": ["Client", "PaymentDelay"],
    "ProductParams": ["Product", "RMLead", "RMCost", "ContractCost", "PipeTime", "DeliveryTime"],
    "PendingCash": ["Client", "Period", "PendCash"],
    "Cash": ["Parameter", "Value"],
    "ValueTable": ["OrderID", "Client", "Product"],
    "OrderProgress": ["OrderID", "Client", "Product", "CurrentStage", "Quantity", "ExpectedAvailablePeriod"],
  };
  const required = requiredBySheet[state.selectedSheet] || Object.keys(row);
  const primaryIssues = required.filter((field) => row[field] === undefined || row[field] === null || String(row[field]).trim() === "");
  const relatedChecks = [];
  if (client) {
    relatedChecks.push({ label: "Orders for client", ok: rowsFor("Orders").some((item) => String(item.Client) === String(client)) || state.dismissedSuggestions[suggestionKey("Orders for client")] });
    relatedChecks.push({ label: "Payment delay", ok: rowsFor("PaymentDelay").some((item) => String(item.Client) === String(client)) || state.dismissedSuggestions[suggestionKey("Payment delay")] });
    relatedChecks.push({ label: "Pant group", ok: rowsFor("PantGroups").some((item) => String(item.Client) === String(client)) || state.dismissedSuggestions[suggestionKey("Pant group")] });
    relatedChecks.push({ label: "Pending cash", ok: rowsFor("PendingCash").some((item) => String(item.Client) === String(client)) || state.dismissedSuggestions[suggestionKey("Pending cash")] });
  }
  if (product) {
    relatedChecks.push({ label: "Product parameters", ok: rowsFor("ProductParams").some((item) => String(item.Product) === String(product)) || state.dismissedSuggestions[suggestionKey("Product parameters")] });
  }
  if (orderKey) {
    relatedChecks.push({ label: "Receivable value", ok: rowsFor("ValueTable").some((item) => String(item.OrderID || "") === String(orderKey) || (String(item.Client) === String(client) && String(item.Product) === String(product))) || state.dismissedSuggestions[suggestionKey("Receivable value")] });
  }
  return { row, orderId, client, product, orderKey, primaryIssues, relatedChecks };
}

function relatedRowReferences(validation) {
  const refs = [];
  const { orderKey, client, product } = validation;
  const addMatches = (sheetName, predicate) => {
    rowsFor(sheetName).forEach((item, index) => {
      if (predicate(item)) refs.push({ sheet: sheetName, rowIndex: index });
    });
  };
  if (client) {
    addMatches("Orders", (item) => String(item.Client) === String(client));
    addMatches("PaymentDelay", (item) => String(item.Client) === String(client));
    addMatches("PantGroups", (item) => String(item.Client) === String(client));
    addMatches("PendingCash", (item) => String(item.Client) === String(client));
  }
  if (product) {
    addMatches("ProductParams", (item) => String(item.Product) === String(product));
  }
  if (orderKey) {
    addMatches("ValueTable", (item) => String(item.OrderID || "") === String(orderKey) || (String(item.Client) === String(client) && String(item.Product) === String(product)));
    addMatches("OrderProgress", (item) => String(item.OrderID || "") === String(orderKey) || (String(item.Client) === String(client) && String(item.Product) === String(product)));
  }
  return refs;
}

function renderRelatedValues() {
  const container = document.getElementById("relatedValues");
  if (!container || !state.workbook) return;
  const validation = selectedRowValidation();
  const { row, orderId, client, product, orderKey, primaryIssues, relatedChecks, independentColumns, filledFields } = validation;
  const key = rowKey();
  const isPending = Boolean(state.pendingConfirmations[key]);
  const isConfirmed = !isPending && state.confirmedSignatures[key] === rowSignature(row);
  const blocks = [];

  if (!state.selectedSheet || state.selectedRow === null) {
    container.innerHTML = '<div class="empty">Select a sheet row to inspect related values.</div>';
    return;
  }
  if (independentColumns) {
    container.innerHTML = `
      <div class="review-summary ${isPending ? "needs-confirmation" : isConfirmed ? "confirmed" : ""}">
        <strong>${escapeHtml(state.selectedSheet)} row ${state.selectedRow + 1}</strong>
        <span>Independent column values</span>
        <div class="field-checks">
          ${filledFields.length
            ? filledFields.map((item) => fieldCheck(item.field, item.value)).join("")
            : fieldCheck("At least one column value", "")}
        </div>
        <button id="confirmInputBtn" class="confirm-btn" type="button" ${primaryIssues.length ? "disabled" : ""}>
          ${isConfirmed ? "Confirmed" : "Confirm this input row"}
        </button>
        <small>Columns in this sheet are independent lists and settings. A blank Product or cash column does not block confirming a Client value.</small>
      </div>
    `;
    document.getElementById("confirmInputBtn")?.addEventListener("click", confirmSelectedRow);
    return;
  }

  blocks.push(`
    <div class="review-summary ${isPending ? "needs-confirmation" : isConfirmed ? "confirmed" : ""}">
      <strong>${escapeHtml(state.selectedSheet)} row ${state.selectedRow + 1}</strong>
      <span>${escapeHtml(orderKey || client || product || "Select or enter client/product values")}</span>
      <div class="field-checks">
        ${fieldCheck("Client", client)}
        ${fieldCheck("Product", product)}
        ${fieldCheck("OrderID", orderId || orderKey)}
        ${fieldCheck("Order key", orderKey)}
        ${primaryIssues.map((field) => fieldCheck(field, "")).join("")}
        ${relatedChecks.map((check) => `<span class="${check.ok ? "ok" : "needs-value"}">${escapeHtml(check.label)}: ${check.ok ? "Found" : "Review default"}</span>`).join("")}
      </div>
      <button id="confirmInputBtn" class="confirm-btn" type="button" ${primaryIssues.length ? "disabled" : ""}>
        ${isConfirmed ? "Confirmed" : "Confirm this input row"}
      </button>
      <small>${isPending ? "This row has changes. Review linked values and confirm before running." : isConfirmed ? "This input row is confirmed for the next run." : "Loaded workbook row. Edit it if you need changes."}</small>
    </div>
  `);

  if (client) {
    blocks.push(relatedBlock("Client orders", "Orders", rowsFor("Orders").filter((item) => String(item.Client) === String(client)), ["Client", "Product", "Demand", "Value", "Due", "Grace"]));
    blocks.push(relatedBlock("Payment delay", "PaymentDelay", rowsFor("PaymentDelay").filter((item) => String(item.Client) === String(client)), ["Client", "PaymentDelay"], { Client: client, PaymentDelay: 0 }));
    blocks.push(relatedBlock("Pant group", "PantGroups", rowsFor("PantGroups").filter((item) => String(item.Client) === String(client)), ["Client", "PantGroup"], { Client: client, PantGroup: "PF1" }));
    blocks.push(relatedBlock("Pending cash", "PendingCash", rowsFor("PendingCash").filter((item) => String(item.Client) === String(client)), ["Client", "Period", "PendCash"], { Client: client, Period: 1, PendCash: 0 }));
  }
  if (product) {
    blocks.push(relatedBlock("Product parameters", "ProductParams", rowsFor("ProductParams").filter((item) => String(item.Product) === String(product)), ["Product", "RMLead", "RMCost", "ContractCost", "PipeTime", "DeliveryTime"], { Product: product, RMLead: 2, RMCost: 100, ContractCost: 35, PipeTime: 3, DeliveryTime: 1 }));
  }
  if (orderKey) {
    blocks.push(relatedBlock("Receivable value", "ValueTable", rowsFor("ValueTable").filter((item) => String(item.OrderID || "") === String(orderKey) || (String(item.Client) === String(client) && String(item.Product) === String(product))), ["OrderID", "Client", "Product", "CompletionCashPct", "ReceivableValue"], { OrderID: orderKey, Client: client, Product: product, CompletionCashPct: 0.5, ReceivableValue: Number(row.Value || 0) * 0.5 }));
    blocks.push(relatedBlock("Order progress", "OrderProgress", rowsFor("OrderProgress").filter((item) => String(item.OrderID || "") === String(orderKey) || (String(item.Client) === String(client) && String(item.Product) === String(product))), ["OrderID", "Client", "Product", "CurrentStage", "Quantity", "ExpectedAvailablePeriod", "CashAlreadyPaid"], null));
  }
  container.innerHTML = blocks.join("");
  document.getElementById("confirmInputBtn")?.addEventListener("click", confirmSelectedRow);
  attachReviewHandlers(container);
}

function relatedBlock(title, sheetName, rows, columns, defaultRow = null) {
  if (state.dismissedSuggestions[suggestionKey(title)] && !rows.length) {
    return `<div class="related-card dismissed"><strong>${escapeHtml(title)}</strong><span>Marked not needed for this input.</span></div>`;
  }
  if (!rows.length && defaultRow) {
    return `<div class="related-card missing"><strong>${escapeHtml(title)}</strong><span>Needs confirmation. Add these values or mark not needed.</span>${miniRelatedTable([defaultRow], columns, sheetName, true, title)}</div>`;
  }
  if (!rows.length) return `<div class="related-card missing"><strong>${escapeHtml(title)}</strong><span>No related rows found.</span></div>`;
  return `<div class="related-card ok"><strong>${escapeHtml(title)}</strong>${miniRelatedTable(rows.slice(0, 5), columns, sheetName, false, title)}</div>`;
}

function fieldCheck(label, value) {
  const ok = value !== undefined && value !== null && String(value).trim() !== "";
  return `<span class="${ok ? "ok" : "needs-value"}">${escapeHtml(label)}: ${ok ? escapeHtml(value) : "Needs value"}</span>`;
}

function miniRelatedTable(rows, columns, sheetName, isSuggested = false, title = "") {
  return `<table class="mini-related"><thead><tr>${columns.map((column) => `<th>${escapeHtml(column)}</th>`).join("")}<th>Action</th></tr></thead><tbody>${rows.map((row) => {
    const rowIndex = isSuggested ? -1 : workbookRowIndex(sheetName, row);
    return `<tr>${columns.map((column) => {
    const value = row[column];
    return `<td class="${value === undefined || value === null || value === "" ? "needs-value" : ""}">${reviewCellEditor(sheetName, rowIndex, column, value, title)}</td>`;
  }).join("")}<td>${isSuggested
      ? `<button class="mini-action add-suggested" data-review-sheet="${escapeHtml(sheetName)}" data-suggested-title="${escapeHtml(title)}">Add</button><button class="mini-action danger dismiss-suggested" data-suggested-title="${escapeHtml(title)}">Not needed</button>`
      : `<button class="mini-action danger delete-review-row" data-review-sheet="${escapeHtml(sheetName)}" data-review-row="${rowIndex}">Delete row</button>`}</td></tr>`;
  }).join("")}</tbody></table>`;
}

function reviewCellEditor(sheetName, rowIndex, column, value, title = "") {
  const attrs = `class="review-input" data-review-sheet="${escapeHtml(sheetName)}" data-review-row="${rowIndex}" data-review-column="${escapeHtml(column)}" data-suggested-title="${escapeHtml(title)}"`;
  if (sheetName === "OrderProgress" && column === "CurrentStage") {
    return `<select ${attrs}>${currentStageOptions.map((option) => `<option value="${escapeHtml(option)}" ${String(value || "Not Started") === option ? "selected" : ""}>${escapeHtml(option)}</option>`).join("")}</select>`;
  }
  return `<input ${attrs} value="${escapeHtml(value ?? "")}" placeholder="Missing">`;
}

function attachReviewHandlers(container) {
  container.querySelectorAll(".review-input").forEach((input) => {
    input.addEventListener("change", () => {
      const sheetName = input.dataset.reviewSheet;
      const rowIndex = Number(input.dataset.reviewRow);
      const column = input.dataset.reviewColumn;
      if (rowIndex < 0) return;
      updateReviewCell(sheetName, rowIndex, column, input.value);
    });
  });
  container.querySelectorAll(".delete-review-row").forEach((button) => {
    button.addEventListener("click", () => deleteReviewRow(button.dataset.reviewSheet, Number(button.dataset.reviewRow)));
  });
  container.querySelectorAll(".add-suggested").forEach((button) => {
    button.addEventListener("click", () => {
      const sheetName = button.dataset.reviewSheet;
      const row = {};
      button.closest("tr").querySelectorAll(".review-input").forEach((input) => {
        row[input.dataset.reviewColumn] = input.value;
      });
      addSuggestedRow(sheetName, row);
    });
  });
  container.querySelectorAll(".dismiss-suggested").forEach((button) => {
    button.addEventListener("click", () => dismissSuggestion(button.dataset.suggestedTitle));
  });
}

function currentFilters() {
  return {
    client: document.getElementById("clientFilter")?.value || "",
    product: document.getElementById("productFilter")?.value || "",
    start: Number(document.getElementById("timelineStart")?.value || 0),
    end: Number(document.getElementById("timelineEnd")?.value || 999),
    order: state.selectedOrder,
  };
}

function filterData(data) {
  if (!data) return null;
  const filters = currentFilters();
  const orderMatches = (order) => (!filters.order || order === filters.order);
  const baseOrderRows = data.orders.filter((row) =>
    (!filters.client || row.Client === filters.client)
    && (!filters.product || row.Product === filters.product)
    && orderMatches(row.Order)
    && Number(row["Expected Completion Week"] || 0) >= filters.start
    && Number(row["Expected Completion Week"] || 0) <= filters.end
  );
  const allowedOrders = new Set(baseOrderRows.map((row) => row.Order));
  return {
    ...data,
    orders: baseOrderRows,
    schedule: data.schedule.filter((row) =>
      allowedOrders.has(row.order)
      && Number(row.start || 0) <= filters.end
      && Number(row.end || row.start || 0) >= filters.start
    ),
    cashFlow: data.cashFlow.filter((row) => Number(row.week) >= filters.start && Number(row.week) <= filters.end),
    futureReceipts: (data.futureReceipts || []).filter((row) =>
      (!filters.client || row.Client === filters.client)
      && (!filters.product || row.Product === filters.product)
      && (!filters.order || row.OrderID === filters.order)
    ),
  };
}

function populateFilters(data) {
  const clientFilter = document.getElementById("clientFilter");
  const productFilter = document.getElementById("productFilter");
  const end = document.getElementById("timelineEnd");
  const clients = [...new Set(data.orders.map((row) => row.Client))].sort();
  const products = [...new Set(data.orders.map((row) => row.Product))].sort();
  clientFilter.innerHTML = '<option value="">All clients</option>' + clients.map((value) => `<option>${value}</option>`).join("");
  productFilter.innerHTML = '<option value="">All products</option>' + products.map((value) => `<option>${value}</option>`).join("");
  const maxWeek = Math.max(34, ...data.orders.map((row) => Number(row["Expected Completion Week"] || 0)));
  end.value = Math.ceil(maxWeek);
}

function updateKpis(kpis, data) {
  const orders = data?.orders?.length ?? kpis.ordersCompleted;
  const onTime = data?.orders?.filter((row) => row.Status === "On Time").length ?? kpis.onTimeOrders;
  const delay = data?.orders?.reduce((sum, row) => sum + Number(row["Delay (weeks)"] || 0), 0) ?? kpis.totalDelay;
  document.getElementById("kpiDelay").textContent = num(delay, 1);
  document.getElementById("kpiCash").textContent = money(kpis.endingCash);
  document.getElementById("kpiOrders").textContent = `${num(orders)} / ${num(kpis.ordersTotal)}`;
  document.getElementById("kpiOnTime").textContent = `${num(onTime)} on time`;
  document.getElementById("kpiAvgDelay").textContent = num(orders ? delay / orders : 0, 2);
  document.getElementById("kpiCashOut").textContent = money(kpis.maxCashOut);
  document.getElementById("kpiBorrowing").textContent = money(kpis.minimumBorrowing);
  document.getElementById("kpiBorrowingNote").textContent = kpis.borrowingActivated ? "financing fallback used" : "no financing required";
  const completionRate = kpis.ordersTotal ? (orders / kpis.ordersTotal) * 100 : 0;
  document.getElementById("kpiCompletionRate").textContent = `${num(completionRate)}%`;
  const delayCard = document.getElementById("kpiDelay").closest(".kpi");
  delayCard.classList.toggle("is-risk", delay > 0);
  document.getElementById("kpiDelayState").textContent = delay > 0 ? "Needs attention" : "On target";
  const fundingCard = document.getElementById("kpiBorrowingCard") || document.getElementById("kpiBorrowing").closest(".kpi");
  fundingCard.classList.toggle("is-risk", Boolean(kpis.borrowingActivated));
  document.getElementById("kpiFundingState").textContent = kpis.borrowingActivated ? "Fallback active" : "Self-funded";
}

function renderOverview(data) {
  const counts = ["On Time", "Slight Delay", "Delayed"].map((status) => ({
    status,
    orders: data.orders.filter((row) => row.Status === status).length,
  })).filter((row) => row.orders > 0);
  const statusLabels = counts.map((row) => row.status);
  chart("statusChart", {
    type: "doughnut",
    data: { labels: statusLabels, datasets: [{ data: counts.map((row) => row.orders), backgroundColor: statusLabels.map((label) => statusColors[label] || "#64748b"), borderWidth: 0 }] },
    options: { responsive: true, maintainAspectRatio: false, cutout: "66%", plugins: { legend: { position: "bottom" } } },
  });
  table("statusTable", counts, [{ key: "status", label: "Status" }, { key: "orders", label: "Orders", format: (value) => num(value) }]);

  chart("cashOverviewChart", {
    type: "bar",
    data: { labels: data.cashOverview.map((row) => row.metric), datasets: [{ label: "Amount", data: data.cashOverview.map((row) => row.amount), backgroundColor: ["#16a34a", "#dc2626", "#0f172a", "#2563eb", "#7c3aed"], borderRadius: 8 }] },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { ticks: { callback: (value) => money(value) } } } },
  });
  table("cashOverviewTable", data.cashOverview, [{ key: "metric", label: "Metric" }, { key: "amount", label: "Amount", format: (value) => money(value) }]);
}

function axis(maxWeek, scale) {
  const ticks = [];
  for (let week = 0; week <= maxWeek; week += 2) ticks.push(`<div class="tick" style="left:${week * scale}px"><span>${week}</span></div>`);
  return `<div class="axis">${ticks.join("")}</div>`;
}

function renderGantt(rows) {
  const container = document.getElementById("gantt");
  if (!rows.length) {
    container.innerHTML = '<div class="empty">No schedule data available.</div>';
    return;
  }
  const orders = [...new Set(rows.map((row) => row.order))];
  const maxWeek = Math.ceil(Math.max(...rows.map((row) => Number(row.end || row.start || 0)), 34));
  const scale = 44;
  const legend = Object.entries(stageColors).map(([stage, color]) => `<span><i style="background:${color}"></i>${stage}</span>`).join("");
  const body = orders.map((order) => {
    const orderRows = rows.filter((row) => row.order === order);
    const starts = orderRows.map((row) => Number(row.start || 0));
    const ends = orderRows.map((row) => Number(row.end || row.start || 0));
    const minStart = Math.min(...starts);
    const maxEnd = Math.max(...ends);
    const markers = orderRows.map((row) => {
      const left = Number(row.start || 0) * scale;
      const color = stageColors[row.stage] || "#64748b";
      return `<button class="stage-dot" data-order="${row.order}" title="${row.order} | ${row.stage} | Week ${num(row.start)}" style="left:${left}px;background:${color}"></button>`;
    }).join("");
    return `<div class="gantt-row"><div class="row-label" title="${order}">${order}</div><div class="process-line" style="left:${minStart * scale}px;width:${Math.max((maxEnd - minStart) * scale, 12)}px"></div>${markers}</div>`;
  }).join("");
  container.innerHTML = `<div class="legend">${legend}</div><div class="gantt-canvas" style="width:${maxWeek * scale + 280}px">${axis(maxWeek, scale)}${body}</div>`;
  container.querySelectorAll("[data-order]").forEach((el) => el.addEventListener("click", () => focusOrder(el.dataset.order)));
}

function stageClass(stage) {
  return `stage-${cssName(stage)}`;
}

function renderScheduleTable(rows) {
  table("scheduleTable", rows, [
    { key: "order", label: "Order" },
    { key: "client", label: "Client" },
    { key: "product", label: "Product" },
    { key: "stage", label: "Stage" },
    { key: "start", label: "Start", format: (value) => num(value) },
    { key: "end", label: "End", format: (value) => num(value) },
    { key: "quantity", label: "Qty", format: (value) => num(value) },
    { key: "due", label: "Due", format: (value) => num(value) },
    { key: "dueGrace", label: "Due + Grace", format: (value) => num(value) },
    { key: "completion", label: "Completion", format: (value) => num(value) },
    { key: "delay", label: "Delay", format: (value) => num(value, 2) },
  ], (row) => `${stageClass(row.stage)} ${state.selectedOrder === row.order ? "selected-row" : ""}`, (row) => focusOrder(row.order));
}

function renderDueChart(rows) {
  const container = document.getElementById("dueChart");
  if (!rows.length) {
    container.innerHTML = '<div class="empty">No order data available.</div>';
    return;
  }
  const maxWeek = Math.ceil(Math.max(...rows.map((row) => Number(row["Expected Completion Week"] || row["Due + Grace"] || 0)), 34));
  const scale = 48;
  const body = rows.map((row) => {
    const due = Number(row.Due || 0);
    const target = Number(row["Due + Grace"] || due);
    const completion = Number(row["Expected Completion Week"] || target);
    const delay = Number(row["Delay (weeks)"] || 0);
    const color = row["Customer Priority"] === "Advance" ? "#1d4ed8" : row["Customer Priority"] === "Good" ? "#16a34a" : "#f59e0b";
    return `<div class="due-row ${state.selectedOrder === row.Order ? "focused-row" : ""}">
      <div class="row-label" title="${row.Order}">${row.Order}</div>
      <button class="bar focusable-bar" data-order="${row.Order}" title="Due + grace window" style="left:${due * scale}px;width:${Math.max((target - due) * scale, 8)}px;background:#dbeafe"></button>
      <button class="marker focusable-marker" data-order="${row.Order}" title="Delivery completion week ${completion}" style="left:${completion * scale}px;background:${color}"></button>
      <div class="delay-label" style="left:${Math.max(target, completion) * scale + 18}px">${delay.toFixed(1)}w delay</div>
    </div>`;
  }).join("");
  container.innerHTML = `<div class="legend"><span><i style="background:#dbeafe"></i>Due + Grace Window</span><span><i style="background:#1d4ed8"></i>Advance</span><span><i style="background:#16a34a"></i>Good</span><span><i style="background:#f59e0b"></i>Bad/Standard</span></div><div class="due-canvas" style="width:${maxWeek * scale + 340}px">${axis(maxWeek, scale)}${body}</div>`;
  container.querySelectorAll("[data-order]").forEach((el) => el.addEventListener("click", () => focusOrder(el.dataset.order)));
}

function statusClass(status) {
  return `status-${cssName(status)}`;
}

function renderOrdersTable(rows) {
  table("ordersTable", rows, [
    { key: "Order", label: "Order" },
    { key: "Client", label: "Client" },
    { key: "Product", label: "Product" },
    { key: "Customer Priority", label: "Priority" },
    { key: "Demand", label: "Demand", format: (value) => num(value) },
    { key: "Remaining Raw Order Qty", label: "Raw Qty To Buy", format: (value) => num(value) },
    { key: "Already Delivered Qty", label: "Already Delivered", format: (value) => num(value) },
    { key: "Remaining Delivery Qty", label: "Qty Still To Deliver", format: (value) => num(value) },
    { key: "Due", label: "Due", format: (value) => num(value) },
    { key: "Grace", label: "Grace", format: (value) => num(value) },
    { key: "Due + Grace", label: "Due + Grace", format: (value) => num(value) },
    { key: "Expected Completion Week", label: "Completion", format: (value) => num(value) },
    { key: "Delay (weeks)", label: "Delay", format: (value) => num(value, 2) },
    { key: "Status", label: "Status" },
  ], (row) => `${statusClass(row.Status)} ${state.selectedOrder === row.Order ? "selected-row" : ""}`, (row) => focusOrder(row.Order));
}

function renderCash(data) {
  chart("cashFlowChart", {
    type: "line",
    data: {
      labels: data.cashFlow.map((row) => row.week),
      datasets: [
        { label: "Cash Balance", data: data.cashFlow.map((row) => row.cashBalance), borderColor: "#0f172a", backgroundColor: "#0f172a", tension: 0.25 },
        { label: "Cash In", data: data.cashFlow.map((row) => row.cashIn), borderColor: "#16a34a", backgroundColor: "#16a34a", tension: 0.25 },
        { label: "Cash Out", data: data.cashFlow.map((row) => row.cashOut), borderColor: "#dc2626", backgroundColor: "#dc2626", tension: 0.25 },
        { label: "Raw Material Payment", data: data.cashFlow.map((row) => row.rawMaterialPayment), borderColor: "#7c3aed", backgroundColor: "#7c3aed", tension: 0.25 },
        { label: "Contractor Payment", data: data.cashFlow.map((row) => row.contractorPayment), borderColor: "#f59e0b", backgroundColor: "#f59e0b", tension: 0.25 },
        { label: "Pending Cash", data: data.cashFlow.map((row) => row.pendingCash), borderColor: "#2563eb", backgroundColor: "#2563eb", tension: 0.25 },
        { label: "Completion Cash", data: data.cashFlow.map((row) => row.immediateCompletionCash), borderColor: "#0891b2", backgroundColor: "#0891b2", tension: 0.25 },
        { label: "Delayed Receipts", data: data.cashFlow.map((row) => row.futureReceipts), borderColor: "#7dd3fc", backgroundColor: "#7dd3fc", tension: 0.25 },
        { label: "Borrowing", data: data.cashFlow.map((row) => row.borrowing), borderColor: "#db2777", backgroundColor: "#db2777", borderDash: [6, 4], tension: 0.25 },
      ],
    },
    options: { responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false }, plugins: { legend: { position: "top" } }, scales: { y: { ticks: { callback: (value) => money(value) } } } },
  });
  table("cashTable", data.cashFlow, [
    { key: "week", label: "Week", format: (value) => num(value) },
    { key: "cashBalance", label: "Cash Balance", format: (value) => money(value) },
    { key: "cashIn", label: "Cash In", format: (value) => money(value) },
    { key: "cashOut", label: "Cash Out", format: (value) => money(value) },
    { key: "rawMaterialPayment", label: "Raw Material Payment", format: (value) => money(value) },
    { key: "contractorPayment", label: "Contractor Payment", format: (value) => money(value) },
    { key: "pendingCash", label: "Pending Cash", format: (value) => money(value) },
    { key: "immediateCompletionCash", label: "Completion Cash", format: (value) => money(value) },
    { key: "futureReceipts", label: "Delayed Receipts", format: (value) => money(value) },
    { key: "orderCash", label: "Total Order Cash", format: (value) => money(value) },
    { key: "borrowing", label: "Borrowing", format: (value) => money(value) },
    { key: "cumulativeBorrowing", label: "Cumulative Borrowing", format: (value) => money(value) },
  ]);
  table("futureReceiptsTable", data.futureReceipts || [], [
    { key: "OrderID", label: "Order" },
    { key: "Client", label: "Client" },
    { key: "Product", label: "Product" },
    { key: "Delivery Completion Week", label: "Delivery Week", format: (value) => num(value) },
    { key: "Payment Delay (weeks)", label: "Payment Delay", format: (value) => `${num(value)} weeks` },
    { key: "Expected Receipt Week", label: "Expected Receipt", format: (value) => `Week ${num(value)}` },
    { key: "Future Receipt Amount", label: "Amount", format: (value) => money(value) },
    { key: "Receipt Status", label: "Status" },
  ]);
}

function focusOrder(order) {
  state.selectedOrder = state.selectedOrder === order ? "" : order;
  renderCurrentView();
}

function renderCurrentView() {
  if (!state.data) return;
  state.view = filterData(state.data);
  updateKpis(state.data.kpis, state.view);
  const activeTab = document.querySelector(".tab.active")?.dataset.tab || "overview";
  if (activeTab === "overview") {
    renderOverview(state.view);
  } else if (activeTab === "schedule") {
    renderGantt(state.view.schedule);
    renderScheduleTable(state.view.schedule);
  } else if (activeTab === "orders") {
    renderDueChart(state.view.orders);
    renderOrdersTable(state.view.orders);
  } else if (activeTab === "cash") {
    renderCash(state.view);
  }
}

function renderAll(data) {
  state.data = data;
  if (data.workbook) setWorkbook(data.workbook);
  state.data = data;
  populateFilters(data);
  const exportButton = document.getElementById("exportExcelBtn");
  if (exportButton) exportButton.disabled = false;
  document.getElementById("welcome").classList.add("hidden");
  document.getElementById("dashboard").classList.remove("hidden");
  document.getElementById("inputPage").classList.add("hidden");
  showPage("dashboard");
  renderCurrentView();
}

function showPage(page) {
  state.page = page;
  document.getElementById("dashboardNav").classList.toggle("active", page === "dashboard");
  document.getElementById("inputNav").classList.toggle("active", page === "input");
  if (page === "input") {
    document.getElementById("welcome").classList.add("hidden");
    document.getElementById("dashboard").classList.add("hidden");
    document.getElementById("inputPage").classList.remove("hidden");
    renderInputEditor();
    return;
  }
  document.getElementById("inputPage").classList.add("hidden");
  if (state.data) {
    document.getElementById("welcome").classList.add("hidden");
    document.getElementById("dashboard").classList.remove("hidden");
  } else {
    document.getElementById("welcome").classList.remove("hidden");
    document.getElementById("dashboard").classList.add("hidden");
  }
}

async function loadDefaults() {
  const [defaultsResponse, scenariosResponse] = await Promise.all([
    fetch("/api/defaults"),
    fetch("/api/scenarios"),
  ]);
  const data = await defaultsResponse.json();
  const scenarios = await scenariosResponse.json();
  const selector = document.getElementById("scenario");
  selector.innerHTML = (scenarios.scenarios || []).map((scenario) =>
    `<option value="${escapeHtml(scenario.id)}">${escapeHtml(scenario.name)}</option>`
  ).join("");
  selector.value = "baseline";
  updateScenarioDescription(scenarios.scenarios || []);
  selector.dataset.scenarios = JSON.stringify(scenarios.scenarios || []);
  document.getElementById("planningHorizon").value = data.planningHorizon;
  document.getElementById("openingCash").value = data.openingCash;
  if (data.inputWorkbook) setWorkbook(data.inputWorkbook);
}

function updateScenarioDescription(scenarios = null) {
  const selector = document.getElementById("scenario");
  const available = scenarios || JSON.parse(selector.dataset.scenarios || "[]");
  const selected = available.find((scenario) => scenario.id === selector.value);
  document.getElementById("scenarioDescription").textContent = selected?.description || "";
}

async function loadScenario(scenarioId) {
  const selector = document.getElementById("scenario");
  selector.disabled = true;
  setStatus("Loading scenario inputs...", "running");
  try {
    const response = await fetch(`/api/scenarios/${encodeURIComponent(scenarioId)}`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Could not load scenario.");
    setWorkbook(data.inputWorkbook);
    document.getElementById("workbook").value = "";
    document.getElementById("workbookName").textContent = selector.options[selector.selectedIndex].text;
    updateScenarioDescription();
    showPage("input");
    setStatus("Scenario loaded. Review inputs, then run optimization.", "ready");
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    selector.disabled = false;
  }
}

async function loadWorkbookFromFile(file) {
  const form = new FormData();
  form.append("workbook", file);
  const response = await fetch("/api/workbook", { method: "POST", body: form });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Could not load workbook.");
  setWorkbook(data);
}

function currentSolveFormData() {
  const pending = pendingConfirmationList();
  if (pending.length) {
    const first = pending[0];
    state.selectedSheet = first.sheet;
    state.selectedRow = first.rowIndex;
    renderSheetSelector();
    showPage("input");
    setStatus(`Confirm ${pending.length} changed input row${pending.length === 1 ? "" : "s"} before running the model.`, "error");
    return null;
  }
  if (!updatePlanningHorizonHint()) {
    const required = requiredPlanningHorizon();
    setStatus(`Planning horizon must be at least ${required} weeks to cover Due + Grace and current progress.`, "error");
    return null;
  }
  const form = new FormData();
  form.append("workbookJson", JSON.stringify(state.workbook));
  form.append("openingCash", document.getElementById("openingCash").value);
  form.append("planningHorizon", document.getElementById("planningHorizon").value);
  form.append("scenario", document.getElementById("scenario")?.value || "unknown");
  return form;
}

async function solve() {
  const button = document.getElementById("runBtn");
  const form = currentSolveFormData();
  if (!form) return;
  button.disabled = true;
  setStatus("Solving local Pyomo/HiGHS model...", "running");
  try {
    const response = await fetch("/api/solve", { method: "POST", body: form });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Optimization failed.");
    const renderStartedAt = performance.now();
    renderAll(data);
    const renderSeconds = (performance.now() - renderStartedAt) / 1000;
    state.runId = data.runId || "";
    const solveSeconds = Number(data.kpis?.solveSeconds || 0);
    const requestSeconds = Number(data.diagnostics?.requestSeconds || 0);
    const fingerprint = data.diagnostics?.inputFingerprint || "unknown";
    setStatus(
      solveSeconds > 0
        ? `Completed: solver ${solveSeconds.toFixed(1)}s, server ${requestSeconds.toFixed(1)}s, render ${renderSeconds.toFixed(1)}s | input ${fingerprint}`
        : "Optimization completed",
      "ready",
    );
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    button.disabled = false;
  }
}

async function exportExcel() {
  const button = document.getElementById("exportExcelBtn");
  if (!state.runId) {
    setStatus("Run optimization before exporting the report.", "error");
    return;
  }
  button.disabled = true;
  setStatus("Preparing Excel export...", "running");
  try {
    const response = await fetch("/api/export-excel", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ runId: state.runId }),
    });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.error || "Excel export failed.");
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "smartfactory_results.xlsx";
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    setStatus("Excel export downloaded", "ready");
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    button.disabled = false;
  }
}

document.querySelectorAll(".tab").forEach((button) => {
  button.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((tab) => tab.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((panel) => panel.classList.remove("active"));
    button.classList.add("active");
    document.getElementById(button.dataset.tab).classList.add("active");
    renderCurrentView();
  });
});

["clientFilter", "productFilter", "timelineStart", "timelineEnd"].forEach((id) => {
  document.getElementById(id)?.addEventListener("input", () => {
    state.selectedOrder = "";
    renderCurrentView();
  });
});

document.getElementById("planningHorizon")?.addEventListener("input", updatePlanningHorizonHint);
document.getElementById("scenario")?.addEventListener("change", (event) => loadScenario(event.target.value));

document.getElementById("clearSelection").addEventListener("click", () => {
  state.selectedOrder = "";
  document.getElementById("clientFilter").value = "";
  document.getElementById("productFilter").value = "";
  renderCurrentView();
});
document.getElementById("dashboardNav").addEventListener("click", () => showPage("dashboard"));
document.getElementById("inputNav").addEventListener("click", () => showPage("input"));
document.getElementById("sheetSelector").addEventListener("change", (event) => {
  state.selectedSheet = event.target.value;
  state.selectedRow = null;
  renderInputEditor();
});
document.getElementById("addRowBtn").addEventListener("click", addInputRow);
document.getElementById("deleteRowBtn").addEventListener("click", deleteInputRow);
document.getElementById("workbook").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  if (!file) return;
  document.getElementById("workbookName").textContent = file.name;
  try {
    await loadWorkbookFromFile(file);
    setStatus("Workbook loaded into input editor", "ready");
  } catch (error) {
    setStatus(error.message, "error");
  }
});
document.getElementById("runBtn").addEventListener("click", solve);
document.getElementById("exportExcelBtn").addEventListener("click", exportExcel);
enhanceKpiCards();
loadDefaults();
