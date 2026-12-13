/* Generic API-backed management table: search, filters, pagination, create/edit modal, row actions. */
(function () {
  "use strict";
  const { api, toast, confirmDialog, esc, badge, fillBar, fmtDate, kg } = window.Eco;

  const cfg = JSON.parse(document.getElementById("resource-config").textContent);
  const root = document.getElementById("resource-root");
  const state = { page: 1, search: "", filters: {}, data: null, rows: [] };

  // initial filters from the query string (e.g. /manage/bins/?household=3)
  const qs = new URLSearchParams(window.location.search);
  qs.forEach((v, k) => { if (k !== "page") state.filters[k] = v; });

  const NOWRAP = ["link", "datetime", "date", "kg", "money", "badge", "progress"];
  const get = (obj, path) => path.split(".").reduce((o, k) => (o == null ? o : o[k]), obj);
  const interpolate = (tpl, row) => tpl.replace(/\{(\w+)\}/g, (_, k) => encodeURIComponent(row[k] ?? ""));

  function cell(col, row) {
    const v = get(row, col.field);
    switch (col.type) {
      case "badge": return badge(v);
      case "progress": return fillBar(v);
      case "datetime": return fmtDate(v);
      case "date": return fmtDate(v, false);
      case "kg": return kg(v);
      case "money": return v === null || v === undefined || v === "" ? '<span class="text-muted">—</span>' : `${Number(v).toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
      case "bool": return v ? '<i class="bi bi-check-circle-fill text-eco"></i>' : '<i class="bi bi-dash-circle text-muted"></i>';
      case "list": return Array.isArray(v) && v.length ? v.map((x) => `<span class="badge text-bg-light border me-1">${esc(col.item ? x[col.item] : x)}</span>`).join("") : '<span class="text-muted">—</span>';
      case "link": return v ? `<a href="${esc(interpolate(col.url, row))}" class="fw-semibold">${esc(v)}</a>` : '<span class="text-muted">—</span>';
      default: return v === null || v === undefined || v === "" ? '<span class="text-muted">—</span>' : esc(v);
    }
  }

  function visibleActions(row) {
    return (cfg.actions || []).filter((a) => {
      if (!a.show_if) return true;
      return Object.entries(a.show_if).every(([k, want]) => (Array.isArray(want) ? want.includes(row[k]) : row[k] === want));
    });
  }

  // ------------------------------------------------------------------ rendering
  function renderShell() {
    const filters = (cfg.filters || []).map((f) => `<select class="form-select form-select-sm" data-filter="${f.name}" aria-label="${esc(f.label)}" ${f.source ? searchAttrs(f.source) : ""}>
        <option value="">${esc(f.label)}: all</option></select>`).join("");
    const toolbar = (cfg.toolbar || []).map((t, i) => `<button class="btn btn-sm btn-outline-secondary" data-toolbar="${i}"><i class="bi bi-${t.icon} me-1"></i>${esc(t.label)}</button>`).join("");
    root.innerHTML = `${cfg.help ? `<p class="text-muted small mb-2"><i class="bi bi-info-circle me-1"></i>${esc(cfg.help)}</p>` : ""}
      <div class="eco-card">
        <div class="table-toolbar">
          <div class="input-group input-group-sm" style="max-width:280px">
            <span class="input-group-text bg-white"><i class="bi bi-search"></i></span>
            <input type="search" class="form-control" placeholder="Search…" data-search aria-label="Search">
          </div>
          ${filters}
          <div class="ms-auto d-flex gap-2">
            ${toolbar}
            <button class="btn btn-sm btn-outline-secondary" data-pdf title="Download this list as PDF (current filters, all pages)"><i class="bi bi-filetype-pdf me-1"></i>PDF</button>
            <button class="btn btn-sm btn-outline-secondary" data-refresh title="Refresh"><i class="bi bi-arrow-clockwise"></i></button>
            ${cfg.can_create && cfg.form ? `<button class="btn btn-sm btn-primary" data-create><i class="bi bi-plus-lg me-1"></i>New</button>` : ""}
          </div>
        </div>
        <div class="table-responsive"><table class="table eco-table">
          <thead><tr>${cfg.columns.map((c) => `<th>${esc(c.label)}</th>`).join("")}<th class="text-end">Actions</th></tr></thead>
          <tbody data-body></tbody></table></div>
        <div class="table-footer" data-footer></div>
      </div>`;
    root.querySelector("[data-search]").addEventListener("input", debounce((e) => { state.search = e.target.value; state.page = 1; load(); }, 350));
    root.querySelector("[data-refresh]").addEventListener("click", load);
    root.querySelector("[data-pdf]").addEventListener("click", () => {
      const params = new URLSearchParams(Object.entries({ ...state.filters, search: state.search }).filter(([, v]) => v));
      window.location.href = `/manage/${encodeURIComponent(cfg.slug)}/pdf/?${params}`;
    });
    const create = root.querySelector("[data-create]");
    if (create) create.addEventListener("click", () => openForm(null));
    root.querySelectorAll("[data-toolbar]").forEach((b) => b.addEventListener("click", async () => {
      const t = cfg.toolbar[b.dataset.toolbar];
      try { await api(t.api, { method: "POST" }); toast("Done."); load(); } catch (e) { toast(e.detail, "danger"); }
    }));
    root.querySelectorAll("[data-filter]").forEach(async (sel) => {
      const f = cfg.filters.find((x) => x.name === sel.dataset.filter);
      const opts = f.options || (await loadOptions(f.source));
      sel.insertAdjacentHTML("beforeend", opts.map((o) => `<option value="${esc(o.value)}">${esc(o.label)}</option>`).join(""));
      if (state.filters[f.name]) sel.value = state.filters[f.name];
      sel.addEventListener("change", () => { state.filters[f.name] = sel.value; state.page = 1; load(); });
    });
  }

  const footerLink = () => (cfg.footer_link
    ? ` · <a href="${esc(cfg.footer_link.url)}"><i class="bi bi-clock-history me-1"></i>${esc(cfg.footer_link.label)}</a>` : "");

  function renderBody() {
    const body = root.querySelector("[data-body]");
    const cols = cfg.columns.length + 1;
    if (!state.rows.length) {
      body.innerHTML = `<tr><td colspan="${cols}"><div class="empty-state"><i class="bi bi-inbox"></i>${esc(cfg.empty_message || "No records match the current filters.")}</div></td></tr>`;
    } else {
      body.innerHTML = state.rows.map((row, i) => {
        const acts = visibleActions(row);
        const editBtn = cfg.can_edit && cfg.form ? `<li><button class="dropdown-item" data-edit="${i}"><i class="bi bi-pencil me-2"></i>Edit</button></li>` : "";
        const items = acts.map((a, j) => a.url
          ? `<li><a class="dropdown-item" href="${esc(interpolate(a.url, row))}"><i class="bi bi-${a.icon} me-2"></i>${esc(a.label)}</a></li>`
          : `<li><button class="dropdown-item ${a.kind === "danger" ? "text-danger" : ""}" data-act="${i}:${j}"><i class="bi bi-${a.icon} me-2"></i>${esc(a.label)}</button></li>`).join("");
        const menu = editBtn || items ? `<div class="dropdown"><button class="btn btn-sm btn-light border" data-bs-toggle="dropdown" aria-label="Row actions"><i class="bi bi-three-dots"></i></button>
            <ul class="dropdown-menu dropdown-menu-end shadow-sm">${editBtn}${items}</ul></div>` : "";
        return `<tr>${cfg.columns.map((c) => `<td class="${NOWRAP.includes(c.type) ? "text-nowrap" : ""}">${cell(c, row)}</td>`).join("")}<td class="text-end">${menu}</td></tr>`;
      }).join("");
    }
    body.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => openForm(state.rows[b.dataset.edit])));
    body.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", () => {
      const [i, j] = b.dataset.act.split(":").map(Number);
      runAction(visibleActions(state.rows[i])[j], state.rows[i]);
    }));
    const d = state.data;
    const footer = root.querySelector("[data-footer]");
    if (d && d.count !== undefined) {
      const pages = Math.max(1, Math.ceil(d.count / 25));
      footer.innerHTML = `<span>${d.count} record${d.count === 1 ? "" : "s"}${footerLink()}</span>
        <div class="btn-group btn-group-sm"><button class="btn btn-outline-secondary" data-prev ${d.previous ? "" : "disabled"}>‹ Prev</button>
        <span class="btn btn-outline-secondary disabled">Page ${state.page} / ${pages}</span>
        <button class="btn btn-outline-secondary" data-next ${d.next ? "" : "disabled"}>Next ›</button></div>`;
      footer.querySelector("[data-prev]").addEventListener("click", () => { state.page--; load(); });
      footer.querySelector("[data-next]").addEventListener("click", () => { state.page++; load(); });
    } else {
      footer.innerHTML = `<span>${state.rows.length} records${footerLink()}</span>`;
    }
  }

  async function load() {
    const body = root.querySelector("[data-body]");
    body.innerHTML = `<tr><td colspan="${cfg.columns.length + 1}"><div class="p-3"><div class="skeleton mb-2"></div><div class="skeleton mb-2"></div><div class="skeleton"></div></div></td></tr>`;
    try {
      const params = { ...(cfg.fixed_params || {}), ...state.filters, search: state.search, page: state.page };
      const data = await api(cfg.api, { params });
      state.data = Array.isArray(data) ? null : data;
      state.rows = Array.isArray(data) ? data : data.results;
      renderBody();
    } catch (e) {
      body.innerHTML = `<tr><td colspan="${cfg.columns.length + 1}"><div class="empty-state text-danger"><i class="bi bi-exclamation-triangle"></i>${esc(e.detail)}</div></td></tr>`;
    }
  }

  const { modalForm, loadOptions, searchAttrs } = window.Eco.forms;

  function openForm(row) {
    const fields = cfg.form.filter((f) => (row ? !f.create_only : !f.edit_only));
    modalForm({
      title: row ? `Edit ${cfg.title.replace(/ management$/i, "").toLowerCase()}` : `New ${cfg.title.replace(/ management$/i, "").toLowerCase()}`,
      fields, row,
      onSubmit: async (payload) => {
        if (row) { await api(`${cfg.api}${row.id}/`, { method: "PATCH", body: payload }); toast("Saved."); }
        else { await api(cfg.api, { method: "POST", body: payload }); toast("Created."); }
        load();
      },
    });
  }

  async function runAction(a, row) {
    const url = a.api ? interpolate(a.api, row) : `${cfg.api}${row.id}/${a.path ? a.path + "/" : ""}`;
    const method = a.method || "POST";
    const exec = async (payload) => {
      const res = await api(url, { method, body: { ...(a.body || {}), ...(payload || {}) } });
      if (a.show_result && res && res[a.show_result]) {
        const modalEl = document.getElementById("resultModal");
        modalEl.querySelector(".modal-body").innerHTML = `<p class="small text-muted">${esc(res.detail || "")}</p><code class="key-box">${esc(res[a.show_result])}</code>`;
        bootstrap.Modal.getOrCreateInstance(modalEl).show();
      } else {
        toast(res && res.detail ? res.detail : `${a.label}: done.`);
      }
      load();
    };
    try {
      if (a.fields) {
        await modalForm({ title: a.label, fields: a.fields, row: a.method === "PATCH" ? row : null, context: row, submitText: a.label, description: a.help,
          onSubmit: async (payload) => { if (a.confirm && !(await confirmDialog(a.confirm))) return; await exec(payload); } });
        return;
      }
      if (a.confirm && !(await confirmDialog(a.confirm, { danger: a.kind === "danger", okText: a.label }))) return;
      await exec();
    } catch (e) { toast(e.detail, "danger"); }
  }

  function debounce(fn, ms) { let t; return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); }; }

  renderShell();
  load();
})();
