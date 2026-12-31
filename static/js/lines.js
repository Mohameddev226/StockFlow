// Product lines on sales, purchases and transfers: add and remove rows, scan
// barcodes, fill in prices, show stock and add up the total. The server checks
// everything again, so nothing here decides what is saved.

const form = document.querySelector("[data-lines]");

if (form) {
  const products = JSON.parse(document.getElementById("product-data").textContent);
  const rows = form.querySelector("[data-rows]");
  const emptyRow = form.querySelector("[data-empty-row]");
  const count = form.querySelector("[name$='-TOTAL_FORMS']");
  const { currency, stockField } = form.dataset;
  const warehouse = stockField ? form.elements[stockField] : null;

  const visibleRows = () => [...rows.querySelectorAll("[data-line]")].filter((row) => !row.hidden);
  const part = (row, name) => row.querySelector(`[data-${name}]`);

  // Whole cents, so that sums don't pick up rounding errors.
  const cents = (text) => Math.round(Number(text || 0) * 100);
  const money = (amount) => {
    const digits = amount % 100 ? 2 : 0;
    const text = (amount / 100).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: 2 });
    return currency + text;
  };

  const update = () => {
    let total = 0;
    for (const row of visibleRows()) {
      const product = products[part(row, "product").value];
      const quantity = Number(part(row, "quantity").value || 0);
      const hint = part(row, "stock");
      if (product && warehouse?.value) {
        const left = product.stock[warehouse.value] ?? 0;
        hint.textContent = `${left.toLocaleString("en-US")} ${product.unit} in this warehouse`;
        hint.classList.toggle("is-short", quantity > left);
      } else {
        hint.textContent = "";
      }
      if (part(row, "amount")) {
        const sum = quantity * cents(part(row, "amount").value);
        part(row, "line-total").textContent = product ? money(sum) : "";
        total += product ? sum : 0;
      }
    }
    const output = form.querySelector("[data-total]");
    if (output) output.textContent = money(total);
    // The last row stays, because a document needs at least one product.
    const all = visibleRows();
    for (const row of all) part(row, "remove").hidden = all.length < 2;
  };

  const fillAmount = (row) => {
    const field = part(row, "amount");
    if (field) field.value = products[part(row, "product").value]?.amount ?? "";
  };

  const addRow = () => {
    rows.insertAdjacentHTML("beforeend", emptyRow.innerHTML.replaceAll("__prefix__", count.value));
    count.value = Number(count.value) + 1;
    return rows.lastElementChild;
  };

  rows.addEventListener("change", (event) => {
    if (event.target.matches("[data-product]")) fillAmount(event.target.closest("[data-line]"));
    update();
  });
  rows.addEventListener("input", update);
  rows.addEventListener("click", (event) => {
    const button = event.target.closest("[data-remove]");
    if (!button) return;
    const row = button.closest("[data-line]");
    part(row, "delete").value = "on";
    row.hidden = true;
    update();
    part(visibleRows().at(-1), "product").focus();
  });
  warehouse?.addEventListener("change", update);

  const addButton = form.querySelector("[data-add]");
  addButton.hidden = false;
  addButton.addEventListener("click", () => {
    const row = addRow();
    update();
    part(row, "product").focus();
  });

  // A barcode scanner types the code and presses Enter.
  const scan = form.querySelector("[data-scan]");
  const code = scan.querySelector("input");
  const result = scan.querySelector("p");
  scan.hidden = false;
  const addScanned = () => {
    const typed = code.value.trim().toUpperCase();
    if (!typed) return;
    const found = Object.entries(products).find(([, product]) => product.codes.some((c) => c.toUpperCase() === typed));
    if (!found) {
      result.textContent = `No product has the code ${typed}.`;
      code.select();
      return;
    }
    const [key] = found;
    let row = visibleRows().find((line) => part(line, "product").value === key);
    if (row) {
      part(row, "quantity").value = Number(part(row, "quantity").value || 0) + 1;
    } else {
      row = visibleRows().find((line) => !part(line, "product").value) ?? addRow();
      part(row, "product").value = key;
      fillAmount(row);
    }
    update();
    const name = part(row, "product").selectedOptions[0].textContent;
    result.textContent = `${name}: ${part(row, "quantity").value}`;
    code.value = "";
    code.focus();
  };
  scan.querySelector("button").addEventListener("click", addScanned);
  code.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    addScanned();
  });

  // A row that starts with a product, from a link such as "Sell", needs its price.
  for (const row of visibleRows()) {
    if (part(row, "product").value && part(row, "amount") && !part(row, "amount").value) fillAmount(row);
  }
  update();
}
