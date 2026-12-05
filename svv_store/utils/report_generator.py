"""Write the sales report (see orders.reports.build_sales_report) to CSV and PDF files in storage."""
import csv
import io
from datetime import timedelta

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

REPORTS_DIR = "reports"

PRODUCT_HEADERS = ["#", "Product", "Variant", "Units Sold", "Orders", "Revenue"]
ORDER_HEADERS = [
    "#", "Order ID", "Date", "Customer", "Mobile", "Status", "Payment",
    "Items", "Subtotal", "Taxes", "Charges", "Final Amount",
]
MISSING_LABEL = "Items Missing from Product List*"
MISSING_NOTE = (
    "* Value of order lines whose product variant was later edited or deleted in the catalogue. "
    "Those lines no longer exist in the database, so they appear in order totals but not in the "
    "product-wise list or item counts."
)


def _fmt(amount):
    return f"{amount:,.2f}"


def _period_label(report):
    return f"{report['date_from']:%d-%m-%Y} to {report['date_to']:%d-%m-%Y}"


def _summary_rows(report):
    s = report["summary"]
    rows = [
        ("Total Orders", s["total_orders"]),
        ("Total Items Sold", s["items_sold"]),
        ("Items Subtotal", _fmt(s["items_subtotal"])),
        ("Taxes", _fmt(s["taxes"])),
        ("Handling Charges", _fmt(s["handling_charges"])),
        ("Delivery Charges", _fmt(s["delivery_charges"])),
        ("Total Revenue", _fmt(s["total_revenue"])),
        ("Average Order Value", _fmt(s["avg_order_value"])),
        ("Online Orders", f"{s['online_orders']} ({_fmt(s['online_amount'])})"),
        ("Cash on Delivery Orders", f"{s['cod_orders']} ({_fmt(s['cod_amount'])})"),
        ("Not Counted (unpaid / cancelled)", s["excluded_orders"]),
    ]
    if s["missing_items_value"]:
        rows.append((MISSING_LABEL, _fmt(s["missing_items_value"])))
    return rows


def _product_rows(report):
    return [
        [i, p["product_name"], p["variant"], p["units_sold"], p["orders"], _fmt(p["revenue"])]
        for i, p in enumerate(report["products"], 1)
    ]


def _order_rows(report):
    return [
        [
            i, o["order_id"], o["date"], o["customer"], o["mobile"], o["status"], o["payment_method"],
            o["items_count"], _fmt(o["subtotal"]), _fmt(o["taxes"]), _fmt(o["charges"]),
            _fmt(o["final_amount"]),
        ]
        for i, o in enumerate(report["orders"], 1)
    ]


def generate_csv(report, filename):
    buffer = io.StringIO()
    writer = csv.writer(buffer)

    writer.writerow(["Sales Report"])
    writer.writerow(["Period", _period_label(report)])
    writer.writerow(["Generated At", f"{report['generated_at']:%d-%m-%Y %H:%M}"])
    writer.writerow([])

    writer.writerow(["SUMMARY (amounts in INR)"])
    writer.writerows(_summary_rows(report))
    if report["summary"]["missing_items_value"]:
        writer.writerow([MISSING_NOTE])
    writer.writerow([])

    writer.writerow(["ORDERS BY STATUS"])
    writer.writerow(["Status", "Orders", "Amount", "Counted in Sales"])
    for row in report["status_breakdown"]:
        writer.writerow([row["status"], row["orders"], _fmt(row["amount"]), "Yes" if row["counted"] else "No"])
    writer.writerow([])

    writer.writerow(["PRODUCT-WISE SALES"])
    writer.writerow(PRODUCT_HEADERS)
    writer.writerows(_product_rows(report))
    writer.writerow([])

    writer.writerow(["ORDER-WISE SALES"])
    writer.writerow(ORDER_HEADERS)
    writer.writerows(_order_rows(report))

    # utf-8-sig so Excel opens the file with the right encoding
    content = ContentFile(buffer.getvalue().encode("utf-8-sig"))
    # save() may rename on collision; return the name actually written
    return default_storage.save(f"{REPORTS_DIR}/{filename}.csv", content)


def _table(rows, col_widths, numeric_from=None, header=True):
    style = [
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c8c8c8")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    if header:
        style += [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2e7d32")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f3f7f3")]),
        ]
    if numeric_from is not None:
        style.append(("ALIGN", (numeric_from, 0), (-1, -1), "RIGHT"))
    table = Table(rows, colWidths=col_widths, repeatRows=1 if header else 0)
    table.setStyle(TableStyle(style))
    return table


def generate_pdf(report, filename):
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=landscape(A4),
        leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
        title="Sales Report",
    )
    styles = getSampleStyleSheet()
    h1, h2, body = styles["Title"], styles["Heading3"], styles["BodyText"]
    cell = ParagraphStyle("cell", parent=body, fontSize=8, leading=10)
    note = ParagraphStyle("note", parent=body, fontSize=8, textColor=colors.HexColor("#666666"))
    right = ParagraphStyle("right", parent=note, alignment=TA_RIGHT)

    story = [
        Paragraph("Vegga Fresh - Sales Report", h1),
        Paragraph(f"Period: <b>{_period_label(report)}</b>", body),
        Paragraph(f"Generated at {report['generated_at']:%d-%m-%Y %H:%M} (amounts in Rs.)", right),
        Spacer(1, 4 * mm),
        Paragraph("Summary", h2),
        _table([[k, str(v)] for k, v in _summary_rows(report)], [70 * mm, 50 * mm], numeric_from=1, header=False),
        Paragraph("Unpaid checkouts (Initiated) and Cancelled/Failed orders are not counted in sales.", note),
        *([Paragraph(MISSING_NOTE, note)] if report["summary"]["missing_items_value"] else []),
        Spacer(1, 4 * mm),
        Paragraph("Orders by Status", h2),
        _table(
            [["Status", "Orders", "Amount", "Counted"]] + [
                [r["status"], r["orders"], _fmt(r["amount"]), "Yes" if r["counted"] else "No"]
                for r in report["status_breakdown"]
            ] if report["status_breakdown"] else [["Status", "Orders", "Amount", "Counted"], ["-", 0, "0.00", "-"]],
            [60 * mm, 25 * mm, 35 * mm, 25 * mm], numeric_from=1,
        ),
        Spacer(1, 4 * mm),
        Paragraph("Product-wise Sales", h2),
    ]

    product_rows = [[r[0], Paragraph(str(r[1]), cell), *r[2:]] for r in _product_rows(report)]
    story.append(_table(
        [PRODUCT_HEADERS] + (product_rows or [["", "No sales in this period", "", "", "", ""]]),
        [10 * mm, 90 * mm, 30 * mm, 25 * mm, 20 * mm, 35 * mm], numeric_from=3,
    ))
    story += [Spacer(1, 4 * mm), Paragraph("Order-wise Sales", h2)]

    order_rows = [
        [*r[:3], Paragraph(str(r[3]), cell), r[4], Paragraph(str(r[5]), cell), *r[6:]]
        for r in _order_rows(report)
    ]
    s = report["summary"]
    total_row = ["", "Total", "", "", "", "", "", s["items_sold"], _fmt(s["items_subtotal"]), _fmt(s["taxes"]),
                 _fmt(s["handling_charges"] + s["delivery_charges"]), _fmt(s["total_revenue"])]
    orders_table = _table(
        [ORDER_HEADERS] + (order_rows or [["", "No sales in this period"] + [""] * 10]) + [total_row],
        [8 * mm, 22 * mm, 27 * mm, 42 * mm, 24 * mm, 30 * mm, 24 * mm, 13 * mm, 22 * mm, 18 * mm, 18 * mm, 25 * mm],
        numeric_from=7,
    )
    orders_table.setStyle(TableStyle([
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e0e0e0")),
    ]))
    story.append(orders_table)

    doc.build(story)
    return default_storage.save(f"{REPORTS_DIR}/{filename}.pdf", ContentFile(buffer.getvalue()))


def delete_old_reports(max_age=timedelta(days=1)):
    """Reports are regenerated on every request; drop files older than max_age so they don't pile up."""
    try:
        _, files = default_storage.listdir(REPORTS_DIR)
    except FileNotFoundError:
        return
    cutoff = timezone.now() - max_age
    for name in files:
        path = f"{REPORTS_DIR}/{name}"
        try:
            if default_storage.get_modified_time(path) < cutoff:
                default_storage.delete(path)
        except OSError:
            pass
