"use strict";
const $ = (id) => document.getElementById(id);
const el = (tag, text, cls) => {
  const node = document.createElement(tag);
  node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
const data = JSON.parse($("report").textContent);
const { rows, review, counts, regression_counts, after_rules, before_rules } = data;
const compared = ["regressed", "kept", "recovered", "still_invalid"];
const labels = {
  regressed: "Regressed",
  kept: "Still valid",
  still_invalid: "Still invalid",
  recovered: "Recovered",
  excluded: "Excluded",
};
const names = {
  invalid_line: "Invalid JSONL",
  invalid_json: "Invalid output JSON",
  duplicate_id: "Duplicate ID",
  not_completed: "Not completed",
  truncated: "Truncated",
  filtered: "Content filtered",
  refusal: "Refusal",
  ambiguous_output: "Ambiguous output",
  multiple_choices: "Multiple choices",
  http_error: "HTTP error",
  batch_error: "Batch error",
  unsupported: "Unsupported body",
  missing_id: "Missing ID",
  invalid_id: "Invalid ID",
};
const title = (k) => labels[k] ?? names[k] ?? k.replaceAll("_", " ");
const count = (k) => (k === "excluded" ? data.excluded : (counts[k] ?? 0));
const plural = (n, noun) => n.toLocaleString("en-US") + " " + noun + (n === 1 ? "" : "s");
const rowsByLine = new Map(rows.map((r) => [r.line, r]));
const rules = after_rules.filter((r) => Object.hasOwn(regression_counts, r.id));
const reg = count("regressed");
const previous = reg + count("kept");
const selected = new Set(review.map((r) => r.line));
let filter = null,
  page = 0;
const pageSize = 40;
const lineList = () => [...selected].sort((a, b) => a - b);
const covered = () => new Set([...selected].flatMap((line) => rowsByLine.get(line).after));
const aria = (btn, value) => btn.setAttribute("aria-pressed", String(value));
const hiddenPaths = data.paths_hidden;
$("mode").textContent = data.example ? "Synthetic example" : "Offline report";
$("scope").textContent =
  data.compared.toLocaleString("en-US") + " of " + plural(data.records, "row") + " compared";
$("heading").textContent = reg
  ? plural(reg, "previously valid row") + " would fail the new schema"
  : data.compared === 0
    ? "No comparable output"
    : previous
      ? "No observed regressions"
      : "No previously valid rows";
$("intro").textContent = reg
  ? "The proposed schema rejects " +
    reg +
    " of " +
    previous +
    " previously valid rows. Inspect " +
    plural(review.length, "line") +
    " to see all " +
    plural(rules.length, "failing rule") +
    " behind the regressions."
  : "The old schema accepted " +
    previous +
    " compared rows. The proposed schema accepts " +
    (count("kept") + count("recovered")) +
    ". Check exclusions and existing failures separately.";
if (hiddenPaths)
  $("ruletext").textContent =
    "Schema paths were omitted. Select a rule ID to filter the source lines.";
function chooseStatus(k) {
  $("status").value = k;
  $("line").value = "";
  filter = null;
  page = 0;
  repaint();
}
for (const k of [...compared, "excluded"]) {
  const btn = el("button", "", k);
  btn.dataset.key = k;
  btn.append(el("span", title(k)), el("b", String(count(k))));
  btn.addEventListener("click", () =>
    chooseStatus($("status").value === k && filter === null ? "all" : k),
  );
  $("totals").append(btn);
}
$("status").add(new Option("All outcomes", "all"));
for (const k of [
  ...compared,
  "excluded",
  ...Object.keys(counts).filter((k) => !compared.includes(k)),
]) {
  $("status").add(new Option(title(k) + " (" + count(k) + ")", k));
}
$("status").value = reg ? "regressed" : "all";
function toggle(line) {
  if (selected.has(line)) selected.delete(line);
  else selected.add(line);
  repaint();
}
function showPicks() {
  const bag = covered();
  const picks = $("picks");
  picks.replaceChildren();
  for (const line of lineList()) {
    const btn = el("button", "Line " + line + " ×");
    btn.title = "Remove line " + line;
    btn.setAttribute("aria-label", btn.title);
    btn.addEventListener("click", () => toggle(line));
    picks.append(btn);
  }
  if (!selected.size)
    picks.append(
      el(
        "p",
        rules.length
          ? "No lines selected. Check a regressed row below."
          : "No regressed rules to cover.",
      ),
    );
  $("coverage").textContent = bag.size + " / " + plural(rules.length, "rule") + " covered";
  $("picked").textContent = plural(selected.size, "line");
  $("meter").max = rules.length || 1;
  $("meter").value = bag.size;
  $("meter").hidden = !rules.length;
  $("fill").disabled = bag.size === rules.length;
  $("download").disabled = !selected.size;
  $("reset").disabled = !review.length;
  const area = $("rulelist");
  area.replaceChildren();
  for (const r of rules) {
    const ok = bag.has(r.id);
    const btn = el("button", "", ok ? "covered" : "missing");
    btn.dataset.id = r.id;
    aria(btn, r.id === filter);
    const group = el("span", "");
    group.append(
      el("b", "R" + r.id + " · " + r.keyword),
      el("code", r.schema_pointer ?? "Path hidden"),
    );
    if (r.schema_pointer === "") group.lastChild.textContent = "Root schema";
    const state = el("span", "", "state");
    state.append(
      el("small", plural(regression_counts[r.id], "row")),
      el("strong", ok ? "Covered" : "Missing"),
    );
    btn.append(group, state);
    btn.addEventListener("click", () => {
      filter = filter === r.id ? null : r.id;
      $("status").value = "regressed";
      $("line").value = "";
      page = 0;
      repaint();
    });
    area.append(btn);
  }
  if (!rules.length) area.append(el("p", "No rule failed on a previously valid row."));
  $("clear").disabled = filter === null;
}
function showRows() {
  const status = $("status").value,
    line = $("line").value.trim();
  for (const btn of $("totals").children) aria(btn, btn.dataset.key === status);
  const hits = rows.filter((row) => {
    if (status === "excluded" && compared.includes(row.status)) return false;
    if (status !== "excluded" && status !== "all" && row.status !== status) return false;
    if (filter !== null && !row.after.includes(filter)) return false;
    return !line || String(row.line) === line;
  });
  const pages = Math.max(1, Math.ceil(hits.length / pageSize));
  page = Math.min(page, pages - 1);
  $("summary").textContent =
    plural(hits.length, "result") +
    (filter === null ? "" : " · R" + filter) +
    " · Line numbers refer to the saved output file.";
  const body = $("body");
  body.replaceChildren();
  for (const r of hits.slice(page * pageSize, (page + 1) * pageSize)) {
    const row = body.insertRow();
    const pick = row.insertCell();
    if (r.status === "regressed") {
      const check = el("input", "");
      check.type = "checkbox";
      check.checked = selected.has(r.line);
      check.setAttribute("aria-label", "Pick line " + r.line);
      check.onchange = () => {
        toggle(r.line);
        body
          .querySelector('[aria-label="Pick line ' + r.line + '"]')
          ?.focus({ preventScroll: true });
      };
      pick.append(check);
    } else pick.textContent = "—";
    row.insertCell().textContent = String(r.line);
    row
      .insertCell()
      .append(
        el(
          "span",
          title(r.status),
          "pill " + (compared.includes(r.status) ? r.status : "excluded"),
        ),
      );
    for (const side of ["before", "after"]) {
      const cell = row.insertCell();
      if (!compared.includes(r.status)) {
        cell.textContent = "—";
        continue;
      }
      if (!r[side].length) {
        cell.textContent = "Pass";
        continue;
      }
      const names = r[side].map((id) => {
        const rule = (side === "before" ? before_rules : after_rules)[id - 1];
        return (side === "before" ? "B" : "R") + id + " " + rule.keyword;
      });
      cell.textContent = names.join(", ");
    }
  }
  $("pages").hidden = pages < 2;
  $("page").textContent = page + 1 + " / " + pages;
  $("back").disabled = page === 0;
  $("next").disabled = page >= pages - 1;
}
function repaint() {
  showPicks();
  showRows();
}
$("line").oninput = () => {
  page = 0;
  showRows();
};
$("status").onchange = () => chooseStatus($("status").value);
$("clear").onclick = () => chooseStatus("regressed");
$("all").onclick = () => chooseStatus("all");
$("reset").onclick = () => {
  selected.clear();
  for (const r of review) selected.add(r.line);
  repaint();
};
$("fill").onclick = () => {
  const done = covered();
  for (const step of review) {
    const ids = rowsByLine.get(step.line).after;
    if (ids.some((id) => !done.has(id))) {
      selected.add(step.line);
      for (const id of ids) done.add(id);
    }
  }
  repaint();
};
$("download").onclick = () => {
  const payload = {
    lines: lineList(),
    rules: [...covered()].sort((a, b) => a - b),
    total_rules: rules.length,
  };
  const blob = new Blob([JSON.stringify(payload, null, 2) + "\n"], { type: "application/json" });
  const link = el("a", "");
  link.download = "review-lines.json";
  link.href = URL.createObjectURL(blob);
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
};
$("next").onclick = () => {
  page++;
  showRows();
};
$("back").onclick = () => {
  page--;
  showRows();
};
repaint();
