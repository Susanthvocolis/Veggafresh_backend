"""Sales report data, built from real orders for a date range."""
from decimal import Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from orders.models import Order, OrderItem

# Orders in these statuses are not sales: unpaid checkouts and cancelled/failed orders.
NON_SALE_STATUSES = ("Initiated", "Cancelled", "Failed")

ZERO = Decimal("0.00")
MONEY = DecimalField(max_digits=14, decimal_places=2)


def _money(expr):
    return Coalesce(expr, Value(ZERO), output_field=MONEY)


def _qty_label(quantity, unit):
    """1.00 kg -> '1 kg', 0.50 kg -> '0.5 kg'."""
    text = f"{quantity:f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return f"{text} {unit}".strip()


def build_sales_report(date_from, date_to):
    """Return the sales report for orders created between date_from and date_to (inclusive, local time)."""
    in_period = Order.objects.filter(created_at__date__gte=date_from, created_at__date__lte=date_to)
    sales = in_period.exclude(status__name__in=NON_SALE_STATUSES).exclude(status__isnull=True)

    line_value = ExpressionWrapper(F("quantity") * F("price"), output_field=MONEY)

    # ── Summary ──
    totals = sales.aggregate(
        total_orders=Count("id"),
        items_subtotal=_money(Sum("total_amount")),
        taxes=_money(Sum("taxes")),
        handling_charges=_money(Sum("handling_charges")),
        delivery_charges=_money(Sum("delivery_charges")),
        total_revenue=_money(Sum("final_amount")),
        online_orders=Count("id", filter=Q(payment_method="online")),
        online_amount=_money(Sum("final_amount", filter=Q(payment_method="online"))),
        cod_orders=Count("id", filter=Q(payment_method="cod")),
        cod_amount=_money(Sum("final_amount", filter=Q(payment_method="cod"))),
    )
    item_totals = OrderItem.objects.filter(order__in=sales).aggregate(
        items_sold=Coalesce(Sum("quantity"), 0),
        items_value=_money(Sum(line_value)),
    )
    total_orders = totals["total_orders"]
    summary = {
        **totals,
        **item_totals,
        "avg_order_value": (totals["total_revenue"] / total_orders).quantize(ZERO) if total_orders else ZERO,
        # Order lines whose product variant was later deleted are gone (OrderItem cascades on
        # variant delete), so the product-wise list can fall short of the stored order subtotals.
        "missing_items_value": max(totals["items_subtotal"] - item_totals["items_value"], ZERO),
        "excluded_orders": in_period.count() - total_orders,
    }

    # ── Orders by status (all orders in the period, so excluded ones are visible too) ──
    status_breakdown = [
        {
            "status": row["status__name"] or "No status",
            "orders": row["orders"],
            "amount": row["amount"],
            "counted": bool(row["status__name"]) and row["status__name"] not in NON_SALE_STATUSES,
        }
        for row in in_period.values("status__name")
        .annotate(orders=Count("id"), amount=_money(Sum("final_amount")))
        .order_by("-orders")
    ]

    # ── Product-wise sales ──
    products = [
        {
            "product_name": row["product_variant__product__name"],
            "variant": _qty_label(row["product_variant__quantity"], row["product_variant__unit"]),
            "units_sold": row["units_sold"],
            "orders": row["orders"],
            "revenue": row["revenue"],
        }
        for row in OrderItem.objects.filter(order__in=sales)
        .values(
            "product_variant_id",
            "product_variant__product__name",
            "product_variant__quantity",
            "product_variant__unit",
        )
        .annotate(
            units_sold=Sum("quantity"),
            orders=Count("order", distinct=True),
            revenue=_money(Sum(line_value)),
        )
        .order_by("-revenue", "product_variant__product__name")
    ]

    # ── Order-wise list ──
    orders = []
    order_rows = (
        sales.select_related("user", "address", "status")
        .annotate(items_count=Coalesce(Sum("items__quantity"), 0))
        .order_by("created_at")
    )
    for order in order_rows:
        address, user = order.address, order.user
        customer = (address.full_name if address else "") or (
            f"{user.first_name} {user.last_name}".strip() if user else ""
        )
        mobile = (address.mobile if address else "") or (user.mobile if user else "")
        orders.append({
            "order_id": order.order_id,
            "date": timezone.localtime(order.created_at).strftime("%d-%m-%Y %H:%M"),
            "customer": customer or "-",
            "mobile": mobile or "-",
            "status": order.status.name,
            "payment_method": order.get_payment_method_display(),
            "items_count": order.items_count,
            "subtotal": order.total_amount,
            "taxes": order.taxes,
            "charges": order.handling_charges + order.delivery_charges,
            "final_amount": order.final_amount,
        })

    return {
        "date_from": date_from,
        "date_to": date_to,
        "generated_at": timezone.localtime(),
        "summary": summary,
        "status_breakdown": status_breakdown,
        "products": products,
        "orders": orders,
    }
