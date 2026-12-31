// The sales chart on the reports.

const svgElement = (name, attributes, text) => {
  const element = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  if (text) element.textContent = text;
  return element;
};

// A round step that splits the axis into three to five parts.
const axisStep = (highest) => {
  const power = 10 ** Math.floor(Math.log10(highest / 4));
  return [1, 2, 2.5, 5, 10].map((n) => n * power).find((step) => highest / step <= 5);
};

const axisLabel = (value, currency, largest) => {
  const amount = Math.abs(value).toLocaleString("en-US", largest >= 10000 ? { notation: "compact" } : {});
  return `${value < 0 ? "\u2212" : ""}${currency}${amount}`;
};

function drawChart(chart) {
  const days = JSON.parse(document.getElementById("sales-series").textContent);
  const { width, height } = chart.getBoundingClientRect();
  const { currency } = chart.dataset;
  if (!width) return;

  // The server only sends profit to people who may see it.
  const lines = [{ name: "Sales", value: "amount", text: "text", style: "" }];
  if ("profit" in days[0]) {
    lines.push({ name: "Gross profit", value: "profit", text: "profit_text", style: " is-profit" });
  }
  const values = days.flatMap((day) => lines.map((line) => day[line.value]));
  // Goods sold below their cost put the profit under zero.
  const lowest = Math.min(0, ...values);
  // An axis that stops at zero would have no height, for example with free items.
  const highest = Math.max(0, ...values) || (lowest ? 0 : 1);
  const step = axisStep(highest - lowest);
  const [first, last] = [Math.floor(lowest / step), Math.ceil(highest / step)];
  const [bottom, top] = [first * step, last * step];
  const ticks = Array.from({ length: last - first + 1 }, (_, i) => (first + i) * step);

  const largest = Math.max(top, -bottom);
  const labels = ticks.map((tick) => axisLabel(tick, currency, largest));
  const left = Math.max(...labels.map((label) => label.length)) * 7 + 14;
  const plot = { left, right: width - 12, top: 10, bottom: height - 28 };
  const x = (index) => plot.left + (index / (days.length - 1)) * (plot.right - plot.left);
  const y = (amount) => plot.bottom - ((amount - bottom) / (top - bottom)) * (plot.bottom - plot.top);

  const svg = svgElement("svg", {
    tabindex: 0,
    role: "img",
    "aria-labelledby": "sales-title",
    "aria-description": "Use the left and right arrow keys to read each day, or use the table below.",
  });
  ticks.forEach((tick, i) => {
    svg.append(
      svgElement("line", { class: tick === 0 && bottom < 0 ? "grid zero" : "grid", x1: plot.left, x2: plot.right, y1: y(tick), y2: y(tick) }),
      svgElement("text", { x: plot.left - 10, y: y(tick) + 4, "text-anchor": "end" }, labels[i]),
    );
  });
  // Label as many days as fit, counting back from today.
  const every = Math.ceil(days.length / Math.floor((plot.right - plot.left) / 58));
  for (let i = days.length - 1; i >= 0; i -= every) {
    const anchor = i === days.length - 1 ? "end" : i === 0 ? "start" : "middle";
    const nudge = { end: 12, start: -12, middle: 0 }[anchor];
    svg.append(svgElement("text", { x: x(i) + nudge, y: height - 6, "text-anchor": anchor }, days[i].label));
  }

  const path = (line) => days.map((day, i) => `${i ? "L" : "M"}${x(i)} ${y(day[line.value])}`).join("");
  svg.append(svgElement("path", { class: "area", d: `${path(lines[0])}L${plot.right} ${y(0)}L${plot.left} ${y(0)}Z` }));
  // Sales are drawn last, so they stay on top where the lines meet.
  const drawn = [...lines].reverse();
  drawn.forEach((line) => svg.append(svgElement("path", { class: `line${line.style}`, d: path(line) })));
  const crosshair = svgElement("line", { class: "crosshair", y1: plot.top, y2: plot.bottom, visibility: "hidden" });
  svg.append(crosshair);
  drawn.forEach((line) => {
    days.forEach((day, i) => {
      if (days.length <= 7 || i === days.length - 1) {
        svg.append(svgElement("circle", { class: `dot${line.style}`, cx: x(i), cy: y(day[line.value]), r: 5 }));
      }
    });
  });
  const markers = drawn.map((line) => ({
    line,
    circle: svgElement("circle", { class: `dot${line.style}`, r: 6, visibility: "hidden" }),
  }));
  svg.append(...markers.map((marker) => marker.circle));

  const tip = document.createElement("div");
  tip.className = "chart-tip";
  tip.setAttribute("aria-live", "polite");
  tip.hidden = true;
  const amounts = lines.map((line) => {
    const row = document.createElement("p");
    const amount = document.createElement("strong");
    row.append(amount);
    if (lines.length > 1) {
      row.className = `key${line.style ? " key-profit" : ""}`;
      row.append(` ${line.name}`);
    }
    tip.append(row);
    return { line, amount };
  });
  const date = document.createElement("span");
  tip.append(date);

  let current = days.length - 1;
  const show = (index) => {
    current = Math.min(Math.max(index, 0), days.length - 1);
    const day = days[current];
    const at = { x: x(current), y: y(day.amount) };
    amounts.forEach(({ line, amount }) => { amount.textContent = day[line.text]; });
    date.textContent = day.date;
    tip.hidden = false;
    const beside = at.x + 14 + tip.offsetWidth > width ? at.x - 14 - tip.offsetWidth : at.x + 14;
    const above = Math.min(Math.max(at.y - tip.offsetHeight / 2, 0), plot.bottom - tip.offsetHeight);
    tip.style.transform = `translate(${beside}px, ${above}px)`;
    crosshair.setAttribute("x1", at.x);
    crosshair.setAttribute("x2", at.x);
    crosshair.setAttribute("visibility", "visible");
    markers.forEach(({ line, circle }) => {
      circle.setAttribute("cx", at.x);
      circle.setAttribute("cy", y(day[line.value]));
      circle.setAttribute("visibility", "visible");
    });
  };
  const hide = () => {
    tip.hidden = true;
    crosshair.setAttribute("visibility", "hidden");
    markers.forEach(({ circle }) => circle.setAttribute("visibility", "hidden"));
  };
  const showNearest = (event) => {
    const position = event.clientX - svg.getBoundingClientRect().left - plot.left;
    show(Math.round((position / (plot.right - plot.left)) * (days.length - 1)));
  };
  svg.addEventListener("pointermove", showNearest);
  svg.addEventListener("pointerdown", showNearest);
  svg.addEventListener("pointerleave", hide);
  svg.addEventListener("focus", () => { if (svg.matches(":focus-visible")) show(current); });
  svg.addEventListener("blur", hide);
  svg.addEventListener("keydown", (event) => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!move) return;
    event.preventDefault();
    show(current + move);
  });

  chart.replaceChildren(svg, tip);
}

const resized = new ResizeObserver((entries) => entries.forEach((entry) => drawChart(entry.target)));
resized.observe(document.querySelector("[data-chart]"));
