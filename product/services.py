from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import AIReplyUsage, AccountProfile, Order, OrderItem, Product, SellerSettlement


COMMISSION_RATE = Decimal("0.025")
COD_FEE = Decimal("50.00")
COD_COURIER_SHARE = Decimal("47.00")
COD_PLATFORM_SHARE = Decimal("3.00")
MAX_ORDER_QUANTITY = 20


class InsufficientStock(Exception):
    pass


class InvalidOrderItems(Exception):
    pass


class ReplyRateLimitExceeded(Exception):
    pass


class InvalidOrderTransition(Exception):
    pass


@transaction.atomic
def record_reply_suggestion(seller):
    user_model = get_user_model()
    user_model.objects.select_for_update().get(pk=seller.pk)
    cutoff = timezone.now() - timedelta(hours=1)
    AIReplyUsage.objects.filter(seller=seller, created_at__lt=cutoff).delete()
    if AIReplyUsage.objects.filter(seller=seller, created_at__gte=cutoff).count() >= 20:
        raise ReplyRateLimitExceeded
    AIReplyUsage.objects.create(seller=seller)


@transaction.atomic
def create_order(
    *,
    items,
    buyer=None,
    seller=None,
    recipient_name,
    phone,
    delivery_address,
    payment_method=Order.COD,
    payment_reference="",
    source=Order.SOURCE_MANUAL,
):
    try:
        normalized_items = {}
        for item in items:
            product_id = int(item["product_id"])
            quantity = int(item["quantity"])
            if product_id < 1 or quantity < 1 or quantity > MAX_ORDER_QUANTITY:
                raise InvalidOrderItems
            normalized_items[product_id] = normalized_items.get(product_id, 0) + quantity
        if not normalized_items or any(
            quantity > MAX_ORDER_QUANTITY for quantity in normalized_items.values()
        ):
            raise InvalidOrderItems
    except (KeyError, TypeError, ValueError) as exc:
        raise InvalidOrderItems("Order items are invalid.") from exc

    if source not in dict(Order.SOURCE_CHOICES) or payment_method not in dict(Order.PAYMENT_METHOD_CHOICES):
        raise InvalidOrderItems("Order source or payment method is invalid.")
    if source == Order.SOURCE_WEB and buyer is None:
        raise InvalidOrderItems("A web order must belong to a buyer account.")
    recipient_name = str(recipient_name).strip()
    phone = str(phone).strip()
    delivery_address = str(delivery_address).strip()
    payment_reference = str(payment_reference).strip()
    if not recipient_name or len(recipient_name) > 160 or not phone or len(phone) > 30 or not delivery_address:
        raise InvalidOrderItems("Customer name, phone, and address are required.")
    if payment_method in (Order.BKASH, Order.ROCKET) and not payment_reference:
        raise InvalidOrderItems("A mobile-wallet transaction ID is required.")

    product_query = Product.objects.select_for_update().filter(
        pk__in=normalized_items,
        is_active=True,
        seller__is_active=True,
        seller__marketplace_profile__role=AccountProfile.SELLER,
    )
    if seller is not None:
        product_query = product_query.filter(seller=seller)
    products = {product.pk: product for product in product_query.select_related("seller")}
    if len(products) != len(normalized_items):
        raise InvalidOrderItems("One or more products are unavailable for this seller.")

    seller_subtotals = defaultdict(lambda: Decimal("0.00"))
    subtotal = Decimal("0.00")
    for product_id, quantity in normalized_items.items():
        product = products[product_id]
        if quantity > product.stock:
            raise InsufficientStock(f"Only {product.stock} unit(s) of {product.name} are in stock.")
        line_total = product.price * quantity
        subtotal += line_total
        seller_subtotals[product.seller] += line_total

    for product_id, quantity in normalized_items.items():
        updated = Product.objects.filter(
            pk=product_id,
            stock__gte=quantity,
            is_active=True,
        ).update(stock=F("stock") - quantity)
        if updated != 1:
            raise InsufficientStock("Stock changed while the order was being created.")

    seller_fees = {
        seller_user.pk: (seller_subtotal * COMMISSION_RATE).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP,
        )
        for seller_user, seller_subtotal in seller_subtotals.items()
    }
    commission_total = sum(seller_fees.values(), Decimal("0.00"))
    delivery_fee = COD_FEE if payment_method == Order.COD else Decimal("0.00")
    courier_share = COD_COURIER_SHARE if payment_method == Order.COD else Decimal("0.00")
    platform_share = COD_PLATFORM_SHARE if payment_method == Order.COD else Decimal("0.00")
    order = Order.objects.create(
        buyer=buyer,
        source=source,
        recipient_name=recipient_name,
        phone=phone,
        delivery_address=delivery_address,
        payment_method=payment_method,
        payment_status=(
            Order.PAYMENT_REVIEW
            if payment_method in (Order.BKASH, Order.ROCKET)
            else Order.PAYMENT_PENDING
        ),
        payment_reference=payment_reference,
        item_subtotal=subtotal,
        platform_commission=commission_total,
        delivery_fee=delivery_fee,
        courier_share=courier_share,
        delivery_platform_fee=platform_share,
        total=subtotal + delivery_fee,
    )
    for product_id, quantity in normalized_items.items():
        product = products[product_id]
        OrderItem.objects.create(
            order=order,
            product=product,
            seller=product.seller,
            product_name=product.name,
            unit_price=product.price,
            quantity=quantity,
        )
    for seller_user, seller_subtotal in seller_subtotals.items():
        fee = seller_fees[seller_user.pk]
        SellerSettlement.objects.create(
            order=order,
            seller=seller_user,
            product_subtotal=seller_subtotal,
            commission=fee,
            seller_amount=seller_subtotal - fee,
        )
    return order


@transaction.atomic
def cancel_order(order_id):
    order = Order.objects.select_for_update().get(pk=order_id)
    if order.stock_restored_at is not None:
        return order

    return_order_stock(order, Order.CANCELLED)
    return order


@transaction.atomic
def return_order(order_id):
    order = Order.objects.select_for_update().get(pk=order_id)
    if order.status != Order.DELIVERED:
        raise InvalidOrderTransition("Only delivered orders can be returned.")
    if order.stock_restored_at is not None:
        raise InvalidOrderTransition("Stock was already restored for this order.")

    return_order_stock(order, Order.RETURNED)
    return order


def return_order_stock(order, status):
    quantities = {}
    for product_id, quantity in order.items.exclude(product__isnull=True).values_list("product_id", "quantity"):
        quantities[product_id] = quantities.get(product_id, 0) + quantity

    list(Product.objects.select_for_update().filter(pk__in=quantities))
    for product_id, quantity in quantities.items():
        Product.objects.filter(pk=product_id).update(stock=F("stock") + quantity)

    order.status = status
    order.stock_restored_at = timezone.now()
    order.save(update_fields=["status", "stock_restored_at"])
