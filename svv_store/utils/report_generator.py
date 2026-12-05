import csv
import io
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from django.core.files.storage import default_storage
from django.core.files.base import ContentFile
from django.utils.timezone import now


def generate_csv(data, filename):
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Product Name", "Variant", "Price", "Quantity Sold"])  # customize columns
    for row in data:
        writer.writerow([row['product_name'], row['variant_quantity'], row['price'], row['total_quantity_sold']])

    # save() may rename on collision; return the name actually written
    return default_storage.save(f'reports/{filename}.csv', ContentFile(buffer.getvalue().encode('utf-8')))


def generate_pdf(data, filename):
    buffer = io.BytesIO()
    p = canvas.Canvas(buffer, pagesize=letter)
    p.setFont("Helvetica", 12)

    y = 750
    p.drawString(50, y, "Sales Report")
    y -= 25
    for row in data:
        line = f"{row['product_name']} - {row['variant_quantity']} - {row['price']} - {row['total_quantity_sold']}"
        p.drawString(50, y, line)
        y -= 20

    p.showPage()
    p.save()

    return default_storage.save(f'reports/{filename}.pdf', ContentFile(buffer.getvalue()))
