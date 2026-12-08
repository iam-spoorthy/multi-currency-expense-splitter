let currentGroupId = null;
let me = null;
let rateTable = null;

const isAdmin = () => me && me.role === "admin";

async function loadMe() {
  me = await api("/auth/me");
  $("#user-email").textContent = `${me.email} · ${me.country} (${me.base_currency})`;
  $("#user-role").textContent = me.role;
  document.querySelectorAll(".admin-only").forEach((n) => (n.hidden = !isAdmin()));
  document.querySelectorAll(".user-only").forEach((n) => (n.hidden = isAdmin()));
}

function currencyOptions(selected) {
  return Object.keys(rateTable.rates).map((c) => el("option", { value: c, textContent: c, selected: c === selected }));
}

function addRateRow(code = "", rate = "") {
  const isRef = code === rateTable.reference_currency;
  const row = el("div", { className: "rate-row" },
    el("input", { className: "code", value: code, placeholder: "USD", maxLength: 3, readOnly: isRef }),
    el("span", { textContent: "=" }),
    el("input", { className: "rate", value: rate, placeholder: "rate", type: "number", step: "any", min: "0", readOnly: isRef }),
  );
  if (!isRef) {
    const remove = el("button", { type: "button", className: "small link-danger", textContent: "×", title: "Remove currency" });
    remove.onclick = () => row.remove();
    row.append(remove);
  } else {
    row.append(el("span", { className: "rate-spacer" }));
  }
  $("#rate-rows").append(row);
}

async function loadRates() {
  rateTable = await api("/rates");
  const ref = rateTable.reference_currency;
  document.querySelectorAll(".ref").forEach((n) => (n.textContent = ref));
  const when = rateTable.updated_at ? new Date(rateTable.updated_at * 1000).toLocaleString() : "never";
  $("#rates-meta").textContent = `Last updated ${when} by ${rateTable.updated_by || "unknown"}.`;
  $("#rate-rows").replaceChildren();
  if (isAdmin()) {
    Object.entries(rateTable.rates).forEach(([c, r]) => addRateRow(c, r));
  } else {
    $("#rate-rows").append(
      el("table", { className: "rate-table" }, el("tbody", {},
        ...Object.entries(rateTable.rates).map(([c, r]) =>
          el("tr", {}, el("td", { textContent: `1 ${c}` }), el("td", { className: "num", textContent: money(r, ref) }))
        )
      ))
    );
  }
  $("#group-form").base_currency.replaceChildren(...currencyOptions(me.base_currency));
}

async function loadGroups() {
  const groups = await api("/groups");
  $("#group-list").replaceChildren(
    ...groups.map((g) => {
      const li = el("li", {}, el("span", { textContent: g.name }), el("span", { className: "tag", textContent: g.base_currency }));
      if (isAdmin()) li.append(el("div", { className: "owner", textContent: g.owner_email || "no owner" }));
      if (g.id === currentGroupId) li.classList.add("active");
      li.onclick = () => guarded(() => selectGroup(g.id));
      return li;
    })
  );
  $("#no-groups").hidden = groups.length > 0;
}

function showGroupView(visible) {
  $("#group-view").hidden = !visible;
  $("#empty-view").hidden = visible;
}

async function selectGroup(id) {
  currentGroupId = id;
  await Promise.all([loadGroups(), renderGroup()]);
}

async function renderGroup() {
  if (!currentGroupId) return;
  const [group, summary] = await Promise.all([
    api(`/groups/${currentGroupId}`),
    api(`/groups/${currentGroupId}/summary`),
  ]);
  const base = group.base_currency;
  const hasMembers = group.members.length > 0;
  showGroupView(true);
  $("#group-title").textContent = group.name;
  $("#base-currency").textContent = base;
  $("#no-members").hidden = hasMembers;
  $("#expense-needs-members").hidden = hasMembers;
  $("#expense-form").hidden = !hasMembers;
  $("#no-expenses").hidden = summary.expenses.length > 0;
  $("#expense-table").hidden = summary.expenses.length === 0;
  $("#no-balances").hidden = hasMembers;

  $("#member-list").replaceChildren(
    ...group.members.map((m) => {
      const btn = el("button", { textContent: "×", title: `Remove ${m}` });
      btn.onclick = () => guarded(async () => {
        await api(`/groups/${currentGroupId}/members/${encodeURIComponent(m)}`, { method: "DELETE" });
        await renderGroup();
      });
      return el("li", {}, m, btn);
    })
  );

  const form = $("#expense-form");
  form.paid_by.replaceChildren(...group.members.map((m) => el("option", { value: m, textContent: m })));
  form.currency.replaceChildren(...currencyOptions(base));
  $("#participants").replaceChildren(
    ...group.members.map((m) =>
      el("label", {}, el("input", { type: "checkbox", name: "split_among", value: m, checked: true }), ` ${m}`)
    )
  );

  $("#expense-rows").replaceChildren(
    ...summary.expenses.map((e) => {
      const del = el("button", { className: "small link-danger", textContent: "Delete" });
      del.onclick = () => guarded(async () => {
        if (!confirm(`Delete expense "${e.description}"?`)) return;
        await api(`/groups/${currentGroupId}/expenses/${e.id}`, { method: "DELETE" });
        await renderGroup();
      });
      return el("tr", {},
        el("td", { textContent: e.description }),
        el("td", { textContent: e.paid_by }),
        el("td", { className: "num", textContent: money(e.amount, e.currency) }),
        el("td", { className: "num", textContent: money(e.base_amount, base) }),
        el("td", { textContent: e.split_among.join(", ") }),
        el("td", { className: "num", textContent: money(e.share_per_person, base) }),
        el("td", { className: "num", textContent: money(e.remainder_absorbed_by_payer, base) }),
        el("td", {}, del),
      );
    })
  );

  $("#balance-rows").replaceChildren(
    ...summary.balances.map((b) => {
      const n = Number(b.balance);
      const label = n > 0 ? "is owed" : n < 0 ? "owes" : "settled up";
      const amount = n === 0 ? "" : money(b.balance.replace("-", ""), base);
      return el("tr", {},
        el("td", { textContent: b.member }),
        el("td", { textContent: label }),
        el("td", { className: "num amount", textContent: amount }),
      );
    })
  );

  $("#settlement-list").replaceChildren(
    ...(summary.settlements.length
      ? summary.settlements.map((s) =>
          el("li", {}, el("strong", { textContent: s.from }), " pays ", el("strong", { textContent: s.to }),
            el("span", { className: "amount", textContent: money(s.amount, base) })))
      : [el("li", { className: "hint", textContent: hasMembers ? "Everyone is settled up." : "Nothing to settle yet." })])
  );
}

$("#group-form").onsubmit = (ev) => guarded(async () => {
  ev.preventDefault();
  const f = ev.target;
  const members = f.members.value.split(",").map((s) => s.trim()).filter(Boolean);
  const group = await api("/groups", {
    method: "POST",
    body: { name: f.elements["name"].value, base_currency: f.base_currency.value, members },
  });
  f.reset();
  f.base_currency.value = me.base_currency;
  await selectGroup(group.id);
});

$("#member-form").onsubmit = (ev) => guarded(async () => {
  ev.preventDefault();
  await api(`/groups/${currentGroupId}/members`, { method: "POST", body: { name: ev.target.elements["name"].value } });
  ev.target.reset();
  await renderGroup();
});

$("#add-rate").onclick = () => addRateRow();

$("#rates-form").onsubmit = (ev) => guarded(async () => {
  ev.preventDefault();
  const rates = {};
  document.querySelectorAll("#rate-rows .rate-row").forEach((row) => {
    const code = row.querySelector(".code").value.trim().toUpperCase();
    const rate = row.querySelector(".rate").value.trim();
    if (code || rate) rates[code] = rate;
  });
  try {
    await api("/rates", { method: "PUT", body: { rates } });
  } finally {
    await loadRates();
  }
  await renderGroup();
  toast("Exchange rates saved");
});

$("#expense-form").onsubmit = (ev) => guarded(async () => {
  ev.preventDefault();
  const f = ev.target;
  const split_among = [...f.querySelectorAll("input[name=split_among]:checked")].map((c) => c.value);
  await api(`/groups/${currentGroupId}/expenses`, {
    method: "POST",
    body: {
      description: f.description.value,
      paid_by: f.paid_by.value,
      amount: f.amount.value,
      currency: f.currency.value,
      split_among,
    },
  });
  f.description.value = "";
  f.amount.value = "";
  await renderGroup();
});

$("#delete-group").onclick = () => guarded(async () => {
  if (!confirm("Delete this group and all its expenses?")) return;
  await api(`/groups/${currentGroupId}`, { method: "DELETE" });
  currentGroupId = null;
  showGroupView(false);
  await loadGroups();
});

$("#logout").onclick = () => guarded(async () => {
  await api("/auth/logout", { method: "POST" });
  location.href = "/login";
});

guarded(async () => {
  await loadMe();
  await loadRates();
  await loadGroups();
});
