import os
from datetime import datetime

from django.conf import settings
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.http import FileResponse, Http404
from django.utils.timezone import localdate, now
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from orders.reports import build_sales_report
from utils.report_generator import delete_old_reports, generate_csv, generate_pdf
from utils.signed_url import get_signed_url

CONTENT_TYPES = {
    ".csv": "text/csv",
    ".pdf": "application/pdf",
}


class IsAdminRole(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.role in (user.Role.SUPER_ADMIN, user.Role.ADMIN))


def _parse_date(value, param):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise ValidationError({param: "Use YYYY-MM-DD format."})


class SalesReportExportView(APIView):
    """
    GET /api/v1/generate-sales-report/
      ?order_date_from=YYYY-MM-DD  (default: 1st of the current month)
      ?order_date_to=YYYY-MM-DD    (default: today)
    Builds the sales report from real orders and returns signed CSV/PDF download links.
    """
    permission_classes = [IsAdminRole]

    def get(self, request):
        today = localdate()
        from_param = request.query_params.get("order_date_from")
        to_param = request.query_params.get("order_date_to")
        date_from = _parse_date(from_param, "order_date_from") if from_param else today.replace(day=1)
        date_to = _parse_date(to_param, "order_date_to") if to_param else today
        if date_from > date_to:
            raise ValidationError({"order_date_from": "Must be on or before order_date_to."})

        report = build_sales_report(date_from, date_to)

        delete_old_reports()
        filename = f"sales_report_{date_from:%Y%m%d}_{date_to:%Y%m%d}_{now():%Y%m%d%H%M%S}"
        csv_file_path = generate_csv(report, filename)
        pdf_file_path = generate_pdf(report, filename)

        # Generate signed URLs for the generated files
        csv_url = get_signed_url(csv_file_path,request)
        pdf_url = get_signed_url(pdf_file_path,request)

        # Return response with signed URLs
        return Response({
            "message": "Reports generated successfully",
            "data": {
                "csv_report_url": csv_url,
                "pdf_report_url": pdf_url
            },
            "status_code": 200
        })

class SecureFileDownloadView(APIView):
    def get(self, request):
        signer = TimestampSigner()
        signed_file_path = request.GET.get("file")
        expires = request.GET.get("expires")

        if not signed_file_path or not expires:
            raise Http404("Invalid download request.")

        # Check expiration
        try:
            if float(expires) < now().timestamp():
                raise Http404("URL has expired.")
        except ValueError:
            raise Http404("Invalid expiry timestamp.")

        # Unsigned file path (verify signature)
        try:
            file_path = signer.unsign(signed_file_path)
        except (BadSignature, SignatureExpired):
            raise Http404("Invalid or expired signature.")

        # Resolve inside MEDIA_ROOT only (defence in depth against path traversal)
        media_root = os.path.realpath(settings.MEDIA_ROOT)
        full_path = os.path.realpath(os.path.join(media_root, file_path))
        if not full_path.startswith(media_root + os.sep) or not os.path.isfile(full_path):
            raise Http404("File not found.")

        filename = os.path.basename(full_path)
        content_type = CONTENT_TYPES.get(os.path.splitext(filename)[1].lower(), "application/octet-stream")

        response = FileResponse(
            open(full_path, "rb"),
            as_attachment=True,
            filename=filename,
            content_type=content_type,
        )
        response["Cache-Control"] = "no-store"
        return response
