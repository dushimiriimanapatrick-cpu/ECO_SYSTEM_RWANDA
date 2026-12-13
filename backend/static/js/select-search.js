/* Searchable dropdowns for every <select> of the dashboard (filters, forms, reports …).
 *
 * The native <select> stays the source of truth (its value, its "change" events, options added
 * later by page scripts), so existing code keeps working. Clicking it (or pressing Enter/Space/
 * arrows/typing on it) opens a panel with a search box instead of the native list.
 *
 * Large tables: a select with data-search-api="/api/…" also searches the server (DRF ?search=)
 * while typing, so records beyond the preloaded options can be found and chosen.
 * Opt out with data-no-search. Lists with fewer than MIN_OPTIONS entries keep the native list.
 */
(function () {
  "use strict";
  const MIN_OPTIONS = 6;
  const MAX_SHOWN = 300;
  const esc = (window.Eco && window.Eco.esc) || ((s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])));
  const norm = (s) => String(s ?? "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
  const get = (obj, path) => String(path || "id").split(".").reduce((o, k) => (o == null ? o : o[k]), obj);
  let current = null; // { select, panel }

  function eligible(sel) {
    return sel && sel.tagName === "SELECT" && !sel.multiple && !sel.disabled && !("noSearch" in sel.dataset) &&
      (!!sel.dataset.searchApi || sel.options.length >= MIN_OPTIONS);
  }

  function close(refocus) {
    if (!current) return;
    const { select, panel } = current;
    current = null;
    panel.remove();
    if (refocus) select.focus();
  }

  function choose(sel, value) {
    if (sel.value !== value) {
      sel.value = value;
      sel.dispatchEvent(new Event("input", { bubbles: true }));
      sel.dispatchEvent(new Event("change", { bubbles: true }));
    }
    close(true);
  }

  function place(sel, panel) {
    const r = sel.getBoundingClientRect();
    const width = Math.min(Math.max(r.width, 260), 440);
    const below = window.innerHeight - r.bottom;
    panel.style.width = width + "px";
    panel.style.left = Math.max(8, Math.min(r.left, window.innerWidth - width - 8)) + "px";
    if (below < 260 && r.top > below) { panel.style.top = ""; panel.style.bottom = (window.innerHeight - r.top + 2) + "px"; }
    else { panel.style.bottom = ""; panel.style.top = (r.bottom + 2) + "px"; }
  }

  function openPanel(sel, initial) {
    close(false);
    const panel = document.createElement("div");
    panel.className = "eco-select-panel shadow";
    panel.innerHTML = `<div class="p-2 border-bottom"><div class="input-group input-group-sm">
        <span class="input-group-text bg-white"><i class="bi bi-search"></i></span>
        <input type="search" class="form-control" placeholder="Search…" aria-label="Search options" autocomplete="off"></div></div>
      <div class="eco-select-list" role="listbox"></div><div class="eco-select-hint small text-muted px-2 py-1 border-top d-none"></div>`;
    sel.insertAdjacentElement("afterend", panel); // stays inside modals (Bootstrap focus trap)
    place(sel, panel);
    current = { select: sel, panel };
    const input = panel.querySelector("input");
    const list = panel.querySelector(".eco-select-list");
    const hint = panel.querySelector(".eco-select-hint");
    let items = [];
    let active = -1;
    let timer = null;
    let seq = 0;

    const highlight = () => {
      list.querySelectorAll(".eco-select-item").forEach((el, i) => el.classList.toggle("active", i === active));
      const el = list.children[active];
      if (el && el.scrollIntoView) el.scrollIntoView({ block: "nearest" });
    };

    function render() {
      const t = norm(input.value.trim());
      items = [...sel.options].filter((o) => !o.disabled && (!t || (o.value !== "" && norm(o.text).includes(t))));
      const shown = items.slice(0, MAX_SHOWN);
      list.innerHTML = shown.map((o, i) => `<div class="eco-select-item${o.value === sel.value ? " selected" : ""}${o.value === "" ? " text-muted" : ""}"
          role="option" aria-selected="${o.value === sel.value}" data-i="${i}">${esc(o.text)}</div>`).join("")
        || `<div class="px-3 py-2 text-muted small">${sel.dataset.searchApi && t.length < 2 ? "Type at least 2 letters" : "No match"}</div>`;
      const more = items.length > MAX_SHOWN ? `Showing ${MAX_SHOWN} of ${items.length} – type to narrow the list.` : "";
      hint.textContent = more || hint.dataset.remote || "";
      hint.classList.toggle("d-none", !hint.textContent);
      active = Math.max(0, shown.findIndex((o) => o.value === sel.value));
      if (t && shown.length) active = shown[0].value === "" && shown.length > 1 ? 1 : 0;
      highlight();
    }

    async function remote() {
      const term = input.value.trim();
      if (!sel.dataset.searchApi || term.length < 2 || !window.Eco || !window.Eco.api) return;
      const mine = ++seq;
      hint.dataset.remote = "Searching…";
      render();
      try {
        const d = await window.Eco.api(sel.dataset.searchApi, { params: { search: term, page_size: 50 } });
        if (mine !== seq || !current || current.panel !== panel) return;
        const rows = Array.isArray(d) ? d : d.results || [];
        const known = new Set([...sel.options].map((o) => o.value));
        rows.forEach((row) => {
          const value = String(get(row, sel.dataset.searchValue));
          if (known.has(value)) return;
          const opt = document.createElement("option");
          opt.value = value;
          opt.textContent = get(row, sel.dataset.searchLabel) ?? row.code ?? row.id;
          sel.appendChild(opt);
        });
        hint.dataset.remote = rows.length ? "" : "No match in the database";
      } catch (e) {
        hint.dataset.remote = "Search failed – showing loaded options only";
      }
      render();
    }

    input.value = initial || "";
    input.addEventListener("input", () => { render(); clearTimeout(timer); timer = setTimeout(remote, 300); });
    input.addEventListener("keydown", (e) => {
      const max = Math.min(items.length, MAX_SHOWN) - 1;
      if (e.key === "ArrowDown") { e.preventDefault(); active = Math.min(max, active + 1); highlight(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); active = Math.max(0, active - 1); highlight(); }
      else if (e.key === "Enter") { e.preventDefault(); if (items[active]) choose(sel, items[active].value); }
      else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(true); } // do not close the modal
      else if (e.key === "Tab") close(false);
    });
    list.addEventListener("mousedown", (e) => e.preventDefault()); // keep focus in the search box
    list.addEventListener("click", (e) => {
      const el = e.target.closest(".eco-select-item");
      if (el) choose(sel, items[Number(el.dataset.i)].value);
    });
    render();
    if (initial) { clearTimeout(timer); timer = setTimeout(remote, 300); }
    input.focus();
  }

  // open on click instead of the native list
  document.addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    const sel = e.target.closest ? e.target.closest("select") : null;
    if (sel && eligible(sel)) {
      e.preventDefault();
      if (current && current.select === sel) close(true); else openPanel(sel);
      return;
    }
    if (current && !current.panel.contains(e.target)) close(false);
  }, true);

  // keyboard: Enter / Space / arrows / Alt+Down or a letter on a focused select open the search
  document.addEventListener("keydown", (e) => {
    const sel = e.target;
    if (!eligible(sel) || (current && current.select === sel) || e.ctrlKey || e.metaKey) return;
    const printable = e.key.length === 1 && e.key !== " ";
    if (printable || ["Enter", " ", "ArrowDown", "ArrowUp", "F4"].includes(e.key)) {
      e.preventDefault();
      openPanel(sel, printable ? e.key : "");
    }
  }, true);

  window.addEventListener("resize", () => close(false));
  document.addEventListener("scroll", (e) => { if (current && !current.panel.contains(e.target)) close(false); }, true);

  // magnifier hint on searchable selects (also those created or filled later by page scripts)
  let queued = false;
  function mark() {
    queued = false;
    document.querySelectorAll("select").forEach((s) => s.classList.toggle("eco-searchable", eligible(s)));
  }
  const schedule = () => { if (!queued) { queued = true; requestAnimationFrame(mark); } };
  new MutationObserver(schedule).observe(document.documentElement, { childList: true, subtree: true });
  document.addEventListener("DOMContentLoaded", mark);
  mark();

  window.Eco = window.Eco || {};
  window.Eco.selectSearch = { open: openPanel, close };
})();
