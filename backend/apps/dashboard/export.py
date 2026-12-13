"""PDF download of any management table (users, payments, sensors, bills, ...) for printed hard copies.

The rows come from the same REST endpoint the table uses, called with the signed-in user, so the PDF
contains exactly what that user may see, with the filters and search currently applied on the page.
"""
from datetime import date, datetime

from django.http import Http404
from django.test import RequestFactory
from django.urls import resolve
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from apps.reports import exporters

MAX_ROWS = 5000
PAGE_SIZE = 200


def _get(row, path):
    for key in path.split("."):
        row = row.get(key) if isinstance(row, dict) else None
    return row


def _when(value, with_time=True):
    if not value:
        return ""
    if isinstance(value, str):
        value = parse_datetime(value) or parse_date(value) or value
    if isinstance(value, datetime):
        value = timezone.localtime(value) if timezone.is_aware(value) else value
        return value.strftime("%Y-%m-%d %H:%M" if with_time else "%Y-%m-%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    return str(value)


def format_cell(col, row):
    v = _get(row, col["field"])
    kind = col.get("type")
    if v is None or v == "":
        return ""
    if kind == "bool":
        return "Yes" if v else "No"
    if kind == "datetime":
        return _when(v)
    if kind == "date":
        return _when(v, with_time=False)
    if kind == "badge":
        return str(v).replace("_", " ").capitalize()
    if kind == "money":
        return f"{float(v):,.0f}"
    if kind == "kg":
        return f"{float(v):,.2f} kg"
    if kind == "progress":
        return f"{float(v):.0f}%"
    if kind == "list":
        return ", ".join(str(x.get(col["item"]) if col.get("item") and isinstance(x, dict) else x) for x in v)
    if isinstance(v, dict):
        return str(v.get("name") or v.get("label") or v.get("code") or v)
    if isinstance(v, list):
        return ", ".join(map(str, v))
    return str(v)


def fetch_rows(request, api_path, params):
    """All rows of a list endpoint (every page), as the signed-in user."""
    match = resolve(api_path.split("?")[0])
    rows, page = [], 1
    while len(rows) < MAX_ROWS:
        sub = RequestFactory().get(api_path, {**params, "page": page, "page_size": PAGE_SIZE})
        sub.user = request.user
        sub.session = request.session
        response = match.func(sub, *match.args, **match.kwargs)
        if response.status_code == 404 and page > 1:
            break
        if response.status_code != 200:
            raise Http404("This list cannot be exported.")
        data = response.data
        if isinstance(data, list):
            rows.extend(data)
            break
        rows.extend(data.get("results", []))
        if not data.get("next"):
            break
        page += 1
    return rows[:MAX_ROWS]


def resource_pdf(request, slug, config):
    skip = {"page", "page_size", "format"}
    params = {**config.get("fixed_params", {}), **{k: v for k, v in request.GET.items() if k not in skip and v != ""}}
    rows = fetch_rows(request, config["api"], params)
    columns = config["columns"]
    headers = [(c["field"], c["label"]) for c in columns]
    table = [{c["field"]: format_cell(c, row) for c in columns} for row in rows]
    applied = {k: v for k, v in request.GET.items() if v != "" and k not in skip}
    summary = {"Prepared by": request.user.display_name, "Filters": ", ".join(f"{k} = {v}" for k, v in applied.items()) or "None"}
    return exporters.to_pdf(f"ecosmart-{slug}-{timezone.localdate():%Y%m%d}", config["title"], headers, table, summary)
