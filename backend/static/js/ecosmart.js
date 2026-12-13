/* ECOSMART RWANDA – shared front-end helpers (no framework). */
(function (window) {
  "use strict";

  function getCookie(name) {
    const m = document.cookie.match("(^|;)\\s*" + name + "\\s*=\\s*([^;]+)");
    return m ? decodeURIComponent(m.pop()) : "";
  }

  /** fetch() wrapper for the REST API using the Django session + CSRF token. */
  async function api(url, { method = "GET", body = null, params = null } = {}) {
    if (params) {
      const qs = new URLSearchParams();
      Object.entries(params).forEach(([k, v]) => { if (v !== "" && v !== null && v !== undefined) qs.append(k, v); });
      const s = qs.toString();
      if (s) url += (url.includes("?") ? "&" : "?") + s;
    }
    const opts = { method, credentials: "same-origin", headers: { Accept: "application/json" } };
    if (method !== "GET") {
      opts.headers["X-CSRFToken"] = getCookie("csrftoken");
      opts.headers["Content-Type"] = "application/json";
      opts.body = body ? JSON.stringify(body) : "{}";
    }
    let res;
    try {
      res = await fetch(url, opts);
    } catch (e) {
      throw { status: 0, detail: "Network error – check your connection.", data: null };
    }
    if (res.status === 204 || res.status === 205) return null;
    const ct = res.headers.get("content-type") || "";
    const data = ct.includes("application/json") ? await res.json() : await res.text();
    if (!res.ok) {
      if (res.status === 401 || res.status === 403 && data && data.detail && /credentials/i.test(data.detail)) {
        window.location.href = "/login/?next=" + encodeURIComponent(window.location.pathname);
      }
      throw { status: res.status, detail: errorText(data), data };
    }
    return data;
  }

  function errorText(data) {
    if (!data) return "Request failed.";
    if (typeof data === "string") return data.slice(0, 300);
    if (data.detail) return data.detail;
    if (Array.isArray(data)) return data.join(" ");
    return Object.entries(data).map(([k, v]) => `${k === "non_field_errors" ? "" : k + ": "}${Array.isArray(v) ? v.join(" ") : (typeof v === "object" ? JSON.stringify(v) : v)}`).join(" · ");
  }

  function esc(v) {
    return String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function toast(message, kind = "success") {
    const icons = { success: "check-circle-fill", danger: "exclamation-octagon-fill", warning: "exclamation-triangle-fill", info: "info-circle-fill" };
    const box = document.getElementById("toasts");
    const el = document.createElement("div");
    el.className = `toast align-items-center text-bg-${kind} border-0`;
    el.setAttribute("role", kind === "danger" ? "alert" : "status");
    el.innerHTML = `<div class="d-flex"><div class="toast-body"><i class="bi bi-${icons[kind] || icons.info} me-2"></i>${esc(message)}</div>
      <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast" aria-label="Close"></button></div>`;
    box.appendChild(el);
    const t = new bootstrap.Toast(el, { delay: kind === "danger" ? 8000 : 4000 });
    t.show();
    el.addEventListener("hidden.bs.toast", () => el.remove());
  }

  /** Promise-based confirmation dialog. */
  function confirmDialog(message, { title = "Please confirm", okText = "Confirm", danger = false } = {}) {
    return new Promise((resolve) => {
      const modalEl = document.getElementById("confirmModal");
      modalEl.querySelector(".modal-title").textContent = title;
      modalEl.querySelector(".modal-body").textContent = message;
      const ok = modalEl.querySelector("[data-ok]");
      ok.textContent = okText;
      ok.className = "btn " + (danger ? "btn-danger" : "btn-primary");
      const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
      let answered = false;
      const onOk = () => { answered = true; modal.hide(); resolve(true); };
      ok.addEventListener("click", onOk, { once: true });
      modalEl.addEventListener("hidden.bs.modal", () => { ok.removeEventListener("click", onOk); if (!answered) resolve(false); }, { once: true });
      modal.show();
    });
  }

  const STATUS_TONES = {
    green: ["EMPTY", "NORMAL", "ONLINE", "ACTIVE", "COMPLETED", "ACCEPTED", "AVAILABLE", "RESOLVED", "SUCCESS", "DELIVERED", "COLLECTED", "TRANSFERRED", "PERISHABLE", "DONE", "PAID", "SUCCESSFUL"],
    orange: ["FILLING", "ALMOST_FULL", "PENDING", "ASSIGNED", "WARNING", "FLAGGED", "HIGH", "TRUCK_REQUESTED", "IN_PROGRESS", "OUT_OF_ORDER", "MAINTENANCE", "SIMULATED", "UNPAID"],
    red: ["FULL", "COLLECTION_REQUESTED", "FAILED", "REJECTED", "DANGER", "URGENT", "OFFLINE", "CANCELLED", "SUSPENDED", "AUTH_FAILURE", "ABNORMAL_READING", "OVERDUE"],
    blue: ["ON_THE_WAY", "ON_ROUTE", "COLLECTION_ASSIGNED", "PICKED_UP", "INFO", "NON_PERISHABLE", "COLLECTING", "PHYSICAL", "OPEN"],
    gray: ["NEVER_SEEN", "INACTIVE", "LOW", "UNAVAILABLE", "NORMAL_PRIORITY", "WAIVED"],
  };
  function tone(value) {
    const v = String(value || "").toUpperCase();
    for (const [t, list] of Object.entries(STATUS_TONES)) if (list.includes(v)) return t;
    return "purple";
  }
  function badge(value) {
    if (value === null || value === undefined || value === "") return '<span class="text-muted">—</span>';
    const label = String(value).replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase());
    return `<span class="badge badge-status st-${tone(value)}">${esc(label)}</span>`;
  }
  function fillBar(pct) {
    if (pct === null || pct === undefined || pct === "") return '<span class="text-muted">—</span>';
    const p = Math.max(0, Math.min(100, parseFloat(pct)));
    const color = p >= 95 ? "var(--eco-danger)" : p >= 80 ? "var(--eco-warning)" : "var(--eco-green)";
    return `<div class="d-flex align-items-center gap-2"><div class="fill-bar flex-grow-1"><span style="width:${p}%;background:${color}"></span></div><small class="fw-semibold">${parseFloat(pct).toFixed(0)}%</small></div>`;
  }
  function fmtDate(v, withTime = true) {
    if (!v) return '<span class="text-muted">—</span>';
    const d = new Date(v);
    if (isNaN(d)) return esc(v);
    return esc(withTime ? d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : d.toLocaleDateString(undefined, { dateStyle: "medium" }));
  }
  function kg(v) { return v === null || v === undefined || v === "" ? '<span class="text-muted">—</span>' : `${parseFloat(v).toLocaleString(undefined, { maximumFractionDigits: 2 })} kg`; }
  function timeAgo(v) {
    if (!v) return "never";
    const s = Math.round((Date.now() - new Date(v)) / 1000);
    if (s < 60) return `${s}s ago`;
    if (s < 3600) return `${Math.round(s / 60)} min ago`;
    if (s < 86400) return `${Math.round(s / 3600)} h ago`;
    return `${Math.round(s / 86400)} d ago`;
  }

  /** Poll unread notifications for the bell badge. */
  async function refreshBell() {
    try {
      const d = await api("/api/notifications/unread-count/");
      const b = document.getElementById("bellCount");
      if (b) { b.textContent = d.unread > 99 ? "99+" : d.unread; b.classList.toggle("d-none", !d.unread); }
    } catch (e) { /* ignore */ }
  }
  async function loadBellMenu() {
    const list = document.getElementById("bellList");
    if (!list) return;
    list.innerHTML = '<div class="p-3"><div class="skeleton mb-2"></div><div class="skeleton"></div></div>';
    try {
      const d = await api("/api/notifications/", { params: { page_size: 8 } });
      const items = d.results || [];
      list.innerHTML = items.length ? items.map((n) => `
        <div class="dropdown-item-text border-bottom py-2 ${n.is_read ? "" : "bg-light"}">
          <div class="d-flex justify-content-between gap-2"><strong class="small">${esc(n.title)}</strong>${badge(n.severity)}</div>
          <div class="small text-muted">${esc(n.message)}</div><div class="small text-muted mt-1">${timeAgo(n.created_at)}</div>
        </div>`).join("") : '<div class="p-3 text-muted small text-center">No notifications</div>';
    } catch (e) { list.innerHTML = `<div class="p-3 text-danger small">${esc(e.detail)}</div>`; }
  }

  document.addEventListener("DOMContentLoaded", () => {
    const toggle = document.getElementById("sidebarToggle");
    if (toggle) toggle.addEventListener("click", () => document.querySelector(".eco-sidebar").classList.toggle("show"));
    const bell = document.getElementById("bellButton");
    if (bell) bell.addEventListener("show.bs.dropdown", loadBellMenu);
    if (document.getElementById("bellCount")) setInterval(refreshBell, 30000);
    document.querySelectorAll("[data-django-message]").forEach((el) => toast(el.dataset.djangoMessage, el.dataset.kind || "success"));
  });

  window.Eco = { api, toast, confirmDialog, esc, badge, fillBar, fmtDate, kg, timeAgo, tone, errorText, refreshBell };
})(window);
