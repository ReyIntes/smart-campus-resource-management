"""CSV and PDF reports (extra credit). Both are generated on the server from live database records."""
import csv
from io import BytesIO
from xml.sax.saxutils import escape

from django.http import HttpResponse
from django.utils import timezone
from django.views.decorators.http import require_GET
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from . import services
from .decorators import manager_required
from .models import Reservation
from .utils import fmt_date, parse_date, time_range_label


def csv_safe(value):
    """Stops spreadsheet formula injection: =, +, -, @ at the start of a cell are neutralised."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def filtered_reservations(request):
    qs = Reservation.objects.select_related("resource__building", "requester", "reviewed_by").order_by("start_time")
    status = request.GET.get("status")
    if status in Reservation.Status.values:
        qs = qs.filter(status=status)
    date_from, date_to = parse_date(request.GET.get("date_from")), parse_date(request.GET.get("date_to"))
    if date_from:
        qs = qs.filter(start_time__date__gte=date_from)
    if date_to:
        qs = qs.filter(start_time__date__lte=date_to)
    return qs


@require_GET
@manager_required
def export_reservations_csv(request):
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="reservations-{stamp}.csv"'
    response.write("\ufeff")  # BOM so Excel opens UTF-8 correctly
    writer = csv.writer(response)
    writer.writerow(["ID", "Resource", "Building", "Requester", "Role", "Date", "Time", "Hours", "Attendees", "Status", "Purpose", "Reviewed by", "Remarks"])
    for r in filtered_reservations(request).iterator():
        writer.writerow([csv_safe(v) for v in [
            r.pk, r.resource.name, r.resource.building.name, r.requester.display_name, r.requester.get_role_display(),
            timezone.localtime(r.start_time).date().isoformat(), time_range_label(r.start_time, r.end_time), r.duration_hours,
            r.attendees, r.get_status_display(), r.purpose, r.reviewed_by.display_name if r.reviewed_by else "", r.review_remarks,
        ]])
    request.audit_action, request.audit_details = "EXPORT_CSV", request.GET.urlencode()[:200]
    return response


@require_GET
@manager_required
def export_utilization_pdf(request):
    days = request.GET.get("days", "30")
    stats = services.utilization_stats(int(days) if days.isdigit() else 30, limit=15)
    styles = getSampleStyleSheet()
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                            title="Facility utilization report", author="Smart Campus Resource & Facility Management")
    story = [
        Paragraph("Facility utilization report", styles["Title"]),
        Paragraph(f"Last {stats['days']} days. Generated {timezone.localtime():%B %d, %Y %I:%M %p}.", styles["Normal"]),
        Spacer(1, 6 * mm),
        Paragraph("Hours used by resource", styles["Heading2"]),
    ]
    header_style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1d3b5c")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#b8c4cc")), ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f1f5f7")]),
    ]
    rows = [["Resource", "Hours"]] + [[Paragraph(escape(r["name"]), styles["Normal"]), f"{r['hours']:.1f}"] for r in stats["hours_by_resource"]]
    if len(rows) == 1:
        rows.append(["No approved reservations in this period.", ""])
    table = Table(rows, colWidths=[120 * mm, 40 * mm], repeatRows=1)
    table.setStyle(TableStyle(header_style + [("ALIGN", (1, 0), (1, -1), "RIGHT")]))
    story += [table, Spacer(1, 6 * mm), Paragraph("Requests by status", styles["Heading2"])]
    status_rows = [["Status", "Requests"]] + [[label, str(stats["status_counts"].get(value, 0))] for value, label in Reservation.Status.choices]
    status_table = Table(status_rows, colWidths=[120 * mm, 40 * mm])
    status_table.setStyle(TableStyle(header_style + [("ALIGN", (1, 0), (1, -1), "RIGHT")]))
    story += [status_table, Spacer(1, 6 * mm), Paragraph("Next 15 approved reservations", styles["Heading2"])]
    upcoming = Reservation.objects.filter(status=Reservation.Status.APPROVED, end_time__gt=timezone.now()).select_related("resource", "requester").order_by("start_time")[:15]
    up_rows = [["Resource", "Date", "Time", "Requester"]] + [
        [Paragraph(escape(r.resource.name), styles["Normal"]), fmt_date(r.start_time), time_range_label(r.start_time, r.end_time), Paragraph(escape(r.requester.display_name), styles["Normal"])]
        for r in upcoming
    ]
    if len(up_rows) == 1:
        up_rows.append(["Nothing scheduled.", "", "", ""])
    up_table = Table(up_rows, colWidths=[55 * mm, 38 * mm, 38 * mm, 39 * mm], repeatRows=1)
    up_table.setStyle(TableStyle(header_style))
    story.append(up_table)
    doc.build(story)

    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="utilization-{timezone.localtime():%Y%m%d}.pdf"'
    request.audit_action, request.audit_details = "EXPORT_PDF", f"{stats['days']} days"
    return response
