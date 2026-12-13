/* Shared modal form builder (used by resource tables and detail pages). */
(function () {
  "use strict";
  const { api, esc } = window.Eco;
  const fkCache = {};
  const get = (obj, path) => path.split(".").reduce((o, k) => (o == null ? o : o[k]), obj);
  const interpolate = (tpl, row) => tpl.replace(/\{(\w+)\}/g, (_, k) => encodeURIComponent((row || {})[k] ?? ""));

  /** data-* attributes that let select-search.js query the API while typing (large tables). */
  function searchAttrs(source, row) {
    if (!source || !source.api) return "";
    const url = row ? interpolate(source.api, row) : source.api;
    return `data-search-api="${esc(url)}" data-search-value="${esc(source.value || "id")}" data-search-label="${esc(source.label || "name")}"`;
  }

  async function loadOptions(source, row) {
    const url = row ? interpolate(source.api, row) : source.api;
    if (!fkCache[url]) {
      fkCache[url] = api(url).then((d) => (Array.isArray(d) ? d : d.results).map((o) => ({ value: get(o, source.value || "id"), label: get(o, source.label || "name") ?? o.code ?? o.id })))
        .catch(() => []);
    }
    return fkCache[url];
  }

  async function fieldHtml(f, value, row) {
    const id = `f_${f.name}`;
    const req = f.required ? "required" : "";
    const label = f.type === "hidden" ? "" : `<label class="form-label fw-semibold small" for="${id}">${esc(f.label)}${f.required ? ' <span class="text-danger">*</span>' : ""}</label>`;
    const help = f.help ? `<div class="form-text">${esc(f.help)}</div>` : "";
    const v = value ?? f.default ?? "";
    let input;
    switch (f.type) {
      case "hidden": return `<input type="hidden" name="${f.name}" value="${esc(v)}">`;
      case "textarea": input = `<textarea class="form-control" id="${id}" name="${f.name}" rows="3" ${req}>${esc(v)}</textarea>`; break;
      case "json": input = `<textarea class="form-control font-monospace small" id="${id}" name="${f.name}" rows="4" data-json>${esc(v ? JSON.stringify(v, null, 1) : "")}</textarea>`; break;
      case "bool": return `<div class="form-check form-switch mb-3"><input class="form-check-input" type="checkbox" role="switch" id="${id}" name="${f.name}" ${v === true || v === "true" ? "checked" : ""}>
                           <label class="form-check-label" for="${id}">${esc(f.label)}</label>${help}</div>`;
      case "select":
      case "fk": {
        const opts = f.options || (await loadOptions(f.source, row));
        input = `<select class="form-select" id="${id}" name="${f.name}" ${req} ${f.type === "fk" ? searchAttrs(f.source, row) : ""}><option value="">— select —</option>
          ${opts.map((o) => `<option value="${esc(o.value)}" ${String(o.value) === String(v) ? "selected" : ""}>${esc(o.label)}</option>`).join("")}</select>`;
        break;
      }
      default: {
        const type = { decimal: "number", number: "number", email: "email", password: "password", date: "date", time: "time" }[f.type] || "text";
        const step = f.type === "decimal" ? `step="${f.step || "0.01"}"` : "";
        input = `<input class="form-control" type="${type}" ${step} id="${id}" name="${f.name}" value="${esc(v)}" ${req} ${type === "password" ? 'autocomplete="new-password"' : ""}>`;
      }
    }
    return `<div class="mb-3">${label}${input}<div class="invalid-feedback" data-err="${f.name}"></div>${help}</div>`;
  }

  function collect(form, fields) {
    const out = {};
    for (const f of fields) {
      const el = form.elements[f.name];
      if (!el) continue;
      if (f.type === "bool") out[f.name] = el.checked;
      else if (f.type === "json") { if (el.value.trim()) out[f.name] = JSON.parse(el.value); else out[f.name] = null; }
      else if (el.value === "" && !f.required) out[f.name] = f.type === "fk" || f.type === "decimal" || f.type === "date" ? null : "";
      else out[f.name] = el.value;
    }
    return out;
  }

  async function modalForm({ title, fields, row, context, submitText = "Save", onSubmit, description }) {
    const modalEl = document.getElementById("formModal");
    modalEl.querySelector(".modal-title").textContent = title;
    const form = modalEl.querySelector("form");
    form.innerHTML = '<div class="p-2"><div class="skeleton mb-2"></div><div class="skeleton"></div></div>';
    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
    modal.show();
    const html = await Promise.all(fields.map((f) => fieldHtml(f, row ? get(row, f.name) : undefined, context || row)));
    form.innerHTML = (description ? `<p class="text-muted small">${esc(description)}</p>` : "") + html.join("") + '<div class="alert alert-danger d-none small" data-form-error></div>';
    const btn = modalEl.querySelector("[data-submit]");
    btn.textContent = submitText;
    const handler = async (ev) => {
      ev.preventDefault();
      if (!form.reportValidity()) return;
      form.querySelectorAll(".is-invalid").forEach((el) => el.classList.remove("is-invalid"));
      const errBox = form.querySelector("[data-form-error]");
      errBox.classList.add("d-none");
      let payload;
      try { payload = collect(form, fields); } catch (e) { errBox.textContent = "Invalid JSON: " + e.message; errBox.classList.remove("d-none"); return; }
      btn.disabled = true;
      btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Saving…';
      try {
        await onSubmit(payload);
        modal.hide();
      } catch (e) {
        if (e.data && typeof e.data === "object" && !Array.isArray(e.data)) {
          let unmatched = [];
          Object.entries(e.data).forEach(([k, v]) => {
            const fb = form.querySelector(`[data-err="${k}"]`);
            if (fb && form.elements[k]) { form.elements[k].classList.add("is-invalid"); fb.textContent = Array.isArray(v) ? v.join(" ") : v; }
            else unmatched.push(Array.isArray(v) ? v.join(" ") : (typeof v === "object" ? JSON.stringify(v) : v));
          });
          if (unmatched.length) { errBox.textContent = unmatched.join(" "); errBox.classList.remove("d-none"); }
        } else { errBox.textContent = e.detail; errBox.classList.remove("d-none"); }
      } finally {
        btn.disabled = false;
        btn.textContent = submitText;
      }
    };
    btn.onclick = handler;
    form.onsubmit = handler;
  }

  window.Eco.forms = { modalForm, loadOptions, searchAttrs, interpolate, get };
})();
