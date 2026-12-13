"""CSV and PDF exporters for tabular reports."""
import csv
import io
from decimal import Decimal

from django.http import HttpResponse
from django.utils import timezone


def _cell(value):
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    if value is None:
        return ""
    return str(value)


def to_csv(filename, headers, rows):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}.csv"'
    writer = csv.writer(response)
    writer.writerow([h[1] for h in headers])
    for row in rows:
        writer.writerow([_cell(row.get(h[0])) for h in headers])
    return response


def to_pdf(filename, title, headers, rows, summary=None):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=1.5 * cm, rightMargin=1.5 * cm, topMargin=1.5 * cm, bottomMargin=1.5 * cm)
    styles = getSampleStyleSheet()
    green = colors.HexColor("#16A34A")
    story = [
        Paragraph(f"<font color='#14532D'><b>ECOSMART RWANDA</b></font>", styles["Title"]),
        Paragraph(title, styles["Heading2"]),
        Paragraph(f"Generated {timezone.localtime():%Y-%m-%d %H:%M}", styles["Normal"]),
        Spacer(1, 0.4 * cm),
    ]
    if summary:
        data = [[k, _cell(v)] for k, v in summary.items()]
        t = Table(data, hAlign="LEFT")
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.grey), ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F5F7F6"))]))
        story += [t, Spacer(1, 0.5 * cm)]
    data = [[h[1] for h in headers]] + [[_cell(r.get(h[0])) for h in headers] for r in rows]
    if len(data) == 1:
        data.append(["No data for the selected filters"] + [""] * (len(headers) - 1))
    table = Table(data, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), green), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 8), ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F5F7F6")]),
    ]))
    story.append(table)
    doc.build(story)
    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}.pdf"'
    return response
