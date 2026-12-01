import hashlib
import hmac
import json
import secrets
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.contrib import messages as django_messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import F, Q, Sum
from django.http import (
    HttpResponse,
    HttpResponseBadRequest,
    HttpResponseForbidden,
    HttpResponseNotAllowed,
    JsonResponse,
)
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import timezone
from django.utils.translation import gettext as _

from .decorators import buyer_required, seller_required
from .ai.client import AIInvalidOutput, AIUnavailable
from .ai.order_extraction import extract_order
from .ai.posts import generate_facebook_post
from .ai.replies import generate_reply_suggestion
from .forms import (
    ChatOrderInputForm,
    ChatOrderItemFormSet,
    ChatOrderReviewForm,
    CheckoutForm,
    ComplaintForm,
    GeneratedPostSaveForm,
    InboundReplyForm,
    LiveCommentsForm,
    LiveOrderLineFormSet,
    MarketplaceAuthenticationForm,
    MessageForm,
    PostOptionsForm,
    ProductForm,
    RegistrationForm,
    SellerShippingForm,
    SimulatorMessageForm,
)
from .models import (
    AccountProfile,
    Complaint,
    Conversation,
    ConversationMessage,
    GeneratedPost,
    InboundMessage,
    Order,
    OrderItem,
    PaymentSettings,
    Product,
    SellerSettlement,
)
from .services import (
    COD_COURIER_SHARE,
    COD_FEE,
    COD_PLATFORM_SHARE,
    COMMISSION_RATE,
    InsufficientStock,
    InvalidOrderItems,
    InvalidOrderTransition,
    ReplyRateLimitExceeded,
    cancel_order,
    create_order,
    record_reply_suggestion,
    return_order,
)
from .live_orders import parse_live_comment_lines

MAX_CART_QUANTITY = 20


def _available_products():
    return Product.objects.filter(
        is_active=True,
        seller__is_active=True,
        seller__marketplace_profile__role=AccountProfile.SELLER,
    ).select_related("seller", "seller__marketplace_profile")


def index(request):
    products = _available_products()
    query = request.GET.get("q", "").strip()
    category = request.GET.get("category", "").strip()
    sort = request.GET.get("sort", "newest")
    if query:
        products = products.filter(Q(name__icontains=query) | Q(description__icontains=query))
    if category in dict(Product.CATEGORY_CHOICES):
        products = products.filter(category=category)
    if sort == "price_low":
        products = products.order_by("price", "-created_at")
    elif sort == "price_high":
        products = products.order_by("-price", "-created_at")
    else:
        products = products.order_by("-created_at")
    return render(request, "product/index.html", {
        "products": products,
        "query": query,
        "selected_category": category,
        "selected_sort": sort,
        "categories": Product.CATEGORY_CHOICES,
    })


def product_detail(request, product_id):
    product = get_object_or_404(_available_products(), pk=product_id)
    return render(request, "product/product_detail.html", {"product": product})


def register(request, role):
    if role not in (AccountProfile.BUYER, AccountProfile.SELLER):
        return HttpResponseForbidden()
    if request.user.is_authenticated:
        return redirect("seller_dashboard" if role == AccountProfile.SELLER else "orders")
    form = RegistrationForm(request.POST or None, role=role)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = form.save()
        login(request, user)
        django_messages.success(request, _("Your account is ready."))
        return redirect("seller_dashboard" if role == AccountProfile.SELLER else "home")
    return render(request, "product/register.html", {"form": form, "role": role})


def sign_in(request):
    if request.user.is_authenticated:
        return redirect("admin:index" if request.user.is_staff else "home")
    form = MarketplaceAuthenticationForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        login(request, form.get_user())
        target = request.GET.get("next")
        if target and url_has_allowed_host_and_scheme(
            target,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return redirect(target)
        if form.get_user().is_staff:
            return redirect("admin:index")
        return redirect("seller_dashboard" if AccountProfile.objects.filter(
            user=form.get_user(), role=AccountProfile.SELLER,
        ).exists() else "home")
    return render(request, "product/login.html", {"form": form})


def sign_out(request):
    if request.method != "POST":
        return HttpResponseForbidden("Sign out must be submitted as a POST request.")
    logout(request)
    return redirect("home")


@buyer_required
def cart_add(request, product_id):
    if request.method != "POST":
        return HttpResponseForbidden()
    product = get_object_or_404(_available_products(), pk=product_id)
    cart = request.session.get("marketplace_cart", {})
    key = str(product.pk)
    try:
        quantity = int(cart.get(key, 0))
    except (TypeError, ValueError):
        quantity = 0
    if product.stock < 1:
        django_messages.error(request, _("%(name)s is out of stock.") % {"name": product.name})
        return redirect("cart")
    if quantity >= product.stock or quantity >= MAX_CART_QUANTITY:
        django_messages.error(
            request,
            _("Only %(stock)s unit(s) of %(name)s are in stock.") % {
                "stock": product.stock,
                "name": product.name,
            },
        )
        return redirect("cart")
    cart[key] = quantity + 1
    request.session["marketplace_cart"] = cart
    django_messages.success(request, _("%(name)s was added to your cart.") % {"name": product.name})
    return redirect("cart")


def _cart_rows(request):
    cart = request.session.get("marketplace_cart", {})
    products = _available_products().filter(pk__in=cart.keys())
    rows = []
    valid_cart = {}
    subtotal = Decimal("0.00")
    for product in products:
        try:
            quantity = int(cart.get(str(product.pk), 0))
        except (TypeError, ValueError):
            continue
        if quantity < 1:
            continue
        quantity = min(quantity, MAX_CART_QUANTITY)
        line_total = product.price * quantity
        subtotal += line_total
        valid_cart[str(product.pk)] = quantity
        rows.append({"product": product, "quantity": quantity, "line_total": line_total})
    if valid_cart != cart:
        request.session["marketplace_cart"] = valid_cart
    return rows, subtotal


@buyer_required
def cart_view(request):
    rows, subtotal = _cart_rows(request)
    return render(request, "product/cart.html", {"rows": rows, "subtotal": subtotal})


@buyer_required
def cart_update(request, product_id):
    if request.method != "POST":
        return HttpResponseForbidden()
    cart = request.session.get("marketplace_cart", {})
    key = str(product_id)
    if key not in cart:
        return redirect("cart")
    try:
        quantity = int(request.POST.get("quantity", "0"))
    except ValueError:
        quantity = 0
    if quantity <= 0:
        cart.pop(key, None)
    else:
        product = get_object_or_404(_available_products(), pk=product_id)
        if quantity > MAX_CART_QUANTITY:
            django_messages.error(
                request,
                _("You can order at most %(quantity)s units of one product.") % {
                    "quantity": MAX_CART_QUANTITY,
                },
            )
            return redirect("cart")
        if quantity > product.stock:
            django_messages.error(
                request,
                _("Only %(stock)s unit(s) of %(name)s are in stock.") % {
                    "stock": product.stock,
                    "name": product.name,
                },
            )
            return redirect("cart")
        cart[key] = quantity
    request.session["marketplace_cart"] = cart
    return redirect("cart")


@buyer_required
def checkout(request):
    rows, subtotal = _cart_rows(request)
    if not rows:
        django_messages.info(request, _("Add an available product before checkout."))
        return redirect("home")
    payment_settings = PaymentSettings.load()
    seller_subtotals = defaultdict(lambda: Decimal("0.00"))
    for row in rows:
        seller_subtotals[row["product"].seller] += row["line_total"]
    commission_estimate = sum(
        (value * COMMISSION_RATE).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        for value in seller_subtotals.values()
    )
    form = CheckoutForm(request.POST or None, payment_settings=payment_settings, initial={
        "recipient_name": request.user.get_full_name() or request.user.username,
        "phone": request.user.marketplace_profile.phone,
    })
    if request.method == "POST" and form.is_valid():
        method = form.cleaned_data["payment_method"]
        delivery_fee = COD_FEE if method == Order.COD else Decimal("0.00")
        courier_share = COD_COURIER_SHARE if method == Order.COD else Decimal("0.00")
        delivery_platform_fee = COD_PLATFORM_SHARE if method == Order.COD else Decimal("0.00")

        try:
            order = create_order(
                buyer=request.user,
                items=[
                    {"product_id": row["product"].pk, "quantity": row["quantity"]}
                    for row in rows
                ],
                recipient_name=form.cleaned_data["recipient_name"],
                phone=form.cleaned_data["phone"],
                delivery_address=form.cleaned_data["delivery_address"],
                payment_method=method,
                payment_reference=form.cleaned_data["payment_reference"],
                source=Order.SOURCE_WEB,
            )
        except (InsufficientStock, InvalidOrderItems):
            django_messages.error(
                request,
                _("Stock changed while you were checking out. Review your cart and try again."),
            )
            return redirect("cart")

        request.session["marketplace_cart"] = {}
        django_messages.success(
            request,
            _("Your order was submitted. Mobile-wallet payments require admin verification."),
        )
        return redirect("order_detail", order_id=order.pk)
    return render(request, "product/checkout.html", {
        "form": form,
        "rows": rows,
        "subtotal": subtotal,
        "commission_estimate": commission_estimate,
        "payment_settings": payment_settings,
        "cod_fee": COD_FEE,
    })


@buyer_required
def orders(request):
    order_list = Order.objects.filter(buyer=request.user).prefetch_related("items", "settlements")
    return render(request, "product/orders.html", {"orders": order_list})


@buyer_required
def order_detail(request, order_id):
    order = get_object_or_404(
        Order.objects.prefetch_related("items__seller", "settlements__seller", "complaints"),
        pk=order_id,
        buyer=request.user,
    )
    return render(request, "product/order_detail.html", {"order": order})


@buyer_required
def create_complaint(request, order_id):
    order = get_object_or_404(Order, pk=order_id, buyer=request.user)
    form = ComplaintForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        complaint = form.save(commit=False)
        complaint.buyer = request.user
        complaint.order = order
        complaint.save()
        django_messages.success(request, _("Your complaint was sent to the marketplace admin."))
        return redirect("order_detail", order_id=order.pk)
    return render(request, "product/complaint_form.html", {"form": form, "order": order})


@seller_required
def seller_dashboard(request):
    products = Product.objects.filter(seller=request.user).order_by("-created_at")
    seller_orders = Order.objects.filter(items__seller=request.user).distinct().prefetch_related("items", "settlements")
    settlements = SellerSettlement.objects.filter(seller=request.user).select_related("order")
    today = timezone.localdate()
    today_orders = Order.objects.filter(
        items__seller=request.user,
        created_at__date=today,
    ).distinct().count()
    today_revenue = SellerSettlement.objects.filter(
        seller=request.user,
        order__created_at__date=today,
        order__payment_status=Order.PAYMENT_PAID,
    ).exclude(order__status=Order.CANCELLED).aggregate(total=Sum("seller_amount"))["total"]
    pending_payments = SellerSettlement.objects.filter(
        seller=request.user,
        order__payment_status__in=(Order.PAYMENT_PENDING, Order.PAYMENT_REVIEW),
    ).exclude(order__status=Order.CANCELLED).aggregate(total=Sum("seller_amount"))["total"]
    return render(request, "product/seller_dashboard.html", {
        "products": products,
        "orders": seller_orders,
        "settlements": settlements,
        "today_orders": today_orders,
        "today_revenue": today_revenue or Decimal("0.00"),
        "pending_payments": pending_payments or Decimal("0.00"),
        "low_stock_items": products.filter(is_active=True, stock__lte=3).count(),
    })


@seller_required
def seller_orders(request):
    order_list = Order.objects.filter(items__seller=request.user).distinct().prefetch_related(
        "items__seller",
        "settlements",
    )
    selected_status = request.GET.get("status", "").strip()
    if selected_status in dict(Order.STATUS_CHOICES):
        order_list = order_list.filter(status=selected_status)
    else:
        selected_status = ""
    search_query = request.GET.get("q", "").strip()[:100]
    if search_query:
        order_list = order_list.filter(
            Q(recipient_name__icontains=search_query) | Q(phone__icontains=search_query)
        )
    return render(request, "product/seller_orders.html", {
        "orders": order_list,
        "status_choices": Order.STATUS_CHOICES,
        "selected_status": selected_status,
        "search_query": search_query,
    })


@seller_required
def seller_order_detail(request, order_id):
    order = get_object_or_404(
        Order.objects.filter(items__seller=request.user).distinct().prefetch_related(
            "items__seller",
            "settlements__seller",
        ),
        pk=order_id,
    )
    items = list(order.items.all())
    can_manage = bool(items) and all(item.seller_id == request.user.pk for item in items)
    timeline = [
        {"label": _("Placed"), "at": order.created_at, "complete": True},
        {
            "label": _("Confirmed"),
            "at": None,
            "complete": order.status in (
                Order.CONFIRMED, Order.SHIPPED, Order.DELIVERED, Order.RETURNED,
            ),
        },
        {"label": _("Shipped"), "at": order.shipped_at, "complete": bool(order.shipped_at)},
        {
            "label": _("Delivered"),
            "at": None,
            "complete": order.status in (Order.DELIVERED, Order.RETURNED),
        },
    ]
    if order.status == Order.RETURNED:
        timeline.append({"label": _("Returned"), "at": None, "complete": True})
    return render(request, "product/seller_order_detail.html", {
        "order": order,
        "can_manage": can_manage,
        "can_collect_payment": (
            order.status in (Order.PENDING, Order.CONFIRMED, Order.SHIPPED)
            and order.payment_status != Order.PAYMENT_PAID
        ),
        "timeline": timeline,
        "shipping_form": SellerShippingForm(),
    })


@seller_required
@transaction.atomic
def seller_order_action(request, order_id):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    order = get_object_or_404(
        Order.objects.select_for_update().filter(items__seller=request.user).distinct(),
        pk=order_id,
    )
    items = list(order.items.all())
    if not items or any(item.seller_id != request.user.pk for item in items):
        return HttpResponseForbidden(_("This marketplace order is read-only for your shop."))

    action = request.POST.get("action", "")
    error = ""
    if action == "confirm":
        if order.status == Order.PENDING:
            order.status = Order.CONFIRMED
            order.save(update_fields=["status"])
        else:
            error = _("Only pending orders can be confirmed.")
    elif action in ("ship", "simulate_courier"):
        if order.status != Order.CONFIRMED:
            error = _("Only confirmed orders can be shipped.")
        elif action == "simulate_courier":
            order.courier_name = _("Simulated courier (demo)")
            order.tracking_id = f"SIM-{secrets.token_hex(4).upper()}"
            order.shipped_at = timezone.now()
            order.status = Order.SHIPPED
            order.save(update_fields=["courier_name", "tracking_id", "shipped_at", "status"])
            django_messages.success(request, _("Demo tracking ID %(tracking_id)s was generated.") % {
                "tracking_id": order.tracking_id,
            })
            return redirect("seller_order_detail", order_id=order.pk)
        else:
            shipping_form = SellerShippingForm(request.POST)
            if shipping_form.is_valid():
                order.courier_name = shipping_form.cleaned_data["courier_name"]
                order.tracking_id = shipping_form.cleaned_data["tracking_id"]
                order.shipped_at = timezone.now()
                order.status = Order.SHIPPED
                order.save(update_fields=["courier_name", "tracking_id", "shipped_at", "status"])
            else:
                error = _("Enter a valid courier name and tracking ID.")
    elif action == "collect_payment":
        if order.status not in (Order.PENDING, Order.CONFIRMED, Order.SHIPPED):
            error = _("Payment cannot be collected in this order status.")
        elif order.payment_status == Order.PAYMENT_PAID:
            error = _("Payment has already been collected.")
        else:
            payment_reference = request.POST.get("payment_reference", "").strip()[:100]
            if order.payment_method in (Order.BKASH, Order.ROCKET):
                payment_reference = payment_reference or order.payment_reference
                if not payment_reference:
                    error = _("Add the wallet transaction ID before confirming collection.")
            if not error:
                order.payment_status = Order.PAYMENT_PAID
                order.payment_reference = payment_reference
                order.save(update_fields=["payment_status", "payment_reference"])
    elif action == "delivered":
        if order.status != Order.SHIPPED:
            error = _("Only shipped orders can be marked delivered.")
        elif order.payment_status != Order.PAYMENT_PAID:
            error = _("Collect payment before marking this order delivered.")
        else:
            order.status = Order.DELIVERED
            order.save(update_fields=["status"])
    elif action == "cancel":
        if order.status not in (Order.PENDING, Order.CONFIRMED):
            error = _("Only pending or confirmed orders can be cancelled.")
        else:
            cancel_order(order.pk)
    elif action == "returned":
        if order.status != Order.DELIVERED:
            error = _("Only delivered orders can be marked returned.")
        elif order.payment_status != Order.PAYMENT_PAID:
            error = _("Only paid orders can be marked returned.")
        else:
            try:
                return_order(order.pk)
            except InvalidOrderTransition as exc:
                error = str(exc)
    else:
        error = _("Choose a valid order action.")

    if error:
        django_messages.error(request, error)
    else:
        django_messages.success(request, _("Order updated."))
    return redirect("seller_order_detail", order_id=order.pk)


@seller_required
def seller_live(request):
    comments_form = LiveCommentsForm(request.POST or None)
    if request.method != "POST":
        return render(request, "product/live_input.html", {"form": comments_form})

    action = request.POST.get("action", "")
    if action not in ("review", "confirm"):
        comments_form.is_valid()
        comments_form.add_error(None, _("Choose review or confirm for the live comments."))
        return render(request, "product/live_input.html", {"form": comments_form})
    if not comments_form.is_valid():
        return render(request, "product/live_input.html", {"form": comments_form})

    comments = comments_form.cleaned_data["comments"]
    drafts = parse_live_comment_lines(comments, request.user)
    formset = LiveOrderLineFormSet(
        request.POST if action == "confirm" else None,
        initial=drafts,
        form_kwargs={"seller": request.user},
    )
    if action == "review":
        return render(request, "product/live_review.html", {
            "formset": formset,
            "comments": comments,
        })

    if formset.is_valid():
        try:
            with transaction.atomic():
                for form in formset.forms:
                    if form.cleaned_data.get("DELETE"):
                        continue
                    product = form.cleaned_data["product"]
                    create_order(
                        seller=request.user,
                        items=[{"product_id": product.pk, "quantity": form.cleaned_data["quantity"]}],
                        recipient_name=form.cleaned_data["recipient_name"],
                        phone=form.cleaned_data["phone"],
                        delivery_address=form.cleaned_data["delivery_address"],
                        source=Order.SOURCE_MANUAL,
                    )
        except InsufficientStock:
            formset.add_error(None, _("Stock changed while confirming. Review quantities and try again."))
        except InvalidOrderItems:
            formset.add_error(None, _("A product is no longer available. Review the order lines and try again."))
        else:
            django_messages.success(request, _("Confirmed live orders were created."))
            return redirect("seller_orders")

    return render(request, "product/live_review.html", {
        "formset": formset,
        "comments": comments,
    })


@seller_required
def seller_chat_order(request):
    if request.method == "POST" and request.POST.get("action") == "confirm":
        review_form = ChatOrderReviewForm(request.POST)
        item_formset = ChatOrderItemFormSet(
            request.POST,
            form_kwargs={"seller": request.user},
        )
        if review_form.is_valid() and item_formset.is_valid():
            inbound_message_id = review_form.cleaned_data.get("inbound_message_id")
            inbound_message = None
            if inbound_message_id:
                inbound_message = InboundMessage.objects.filter(
                    pk=inbound_message_id,
                    seller=request.user,
                ).first()
            if inbound_message_id and inbound_message is None:
                review_form.add_error(None, _("This message is unavailable."))
            else:
                try:
                    with transaction.atomic():
                        order = create_order(
                            seller=request.user,
                            items=[
                                {
                                    "product_id": form.cleaned_data["product"].pk,
                                    "quantity": form.cleaned_data["quantity"],
                                }
                                for form in item_formset.forms
                                if form.cleaned_data.get("product") and not form.cleaned_data.get("DELETE")
                            ],
                            recipient_name=review_form.cleaned_data["customer_name"],
                            phone=review_form.cleaned_data["phone"],
                            delivery_address=review_form.cleaned_data["delivery_address"],
                            source=review_form.cleaned_data["source"],
                        )
                        if inbound_message:
                            inbound_message.handled = True
                            inbound_message.save(update_fields=["handled"])
                except InsufficientStock:
                    review_form.add_error(
                        None,
                        _("Stock changed. Review the available quantity and try again."),
                    )
                except InvalidOrderItems as exc:
                    review_form.add_error(None, str(exc))
                else:
                    django_messages.success(
                        request,
                        _("Order #%(id)s was created after your confirmation.") % {"id": order.pk},
                    )
                    return redirect("seller_dashboard")
    elif request.method == "POST":
        input_form = ChatOrderInputForm(request.POST)
        if input_form.is_valid():
            inbound_message_id = input_form.cleaned_data.get("inbound_message_id")
            inbound_message = None
            if inbound_message_id:
                inbound_message = InboundMessage.objects.filter(
                    pk=inbound_message_id,
                    seller=request.user,
                ).first()
            if inbound_message_id and inbound_message is None:
                input_form.add_error(None, _("This message is unavailable."))
            else:
                try:
                    extracted = extract_order(input_form.cleaned_data["message"], request.user)
                except (AIUnavailable, AIInvalidOutput):
                    input_form.add_error(
                        None,
                        _("AI extraction is unavailable. You can still add the order manually."),
                    )
                else:
                    review_form = ChatOrderReviewForm(initial={
                        "inbound_message_id": inbound_message.pk if inbound_message else "",
                        "customer_name": extracted["customer_name"],
                        "phone": extracted["phone"],
                        "delivery_address": extracted["address"],
                        "source": input_form.cleaned_data["source"],
                        "unmatched_text": extracted["unmatched_text"],
                        "notes": extracted["notes"],
                    })
                    item_formset = ChatOrderItemFormSet(
                        initial=[
                            {"product": item["product_id"], "quantity": item["quantity"]}
                            for item in extracted["items"]
                        ],
                        form_kwargs={"seller": request.user},
                    )
                    return render(request, "product/chat_order_review.html", {
                        "form": review_form,
                        "item_formset": item_formset,
                        "extracted": extracted,
                    })
    else:
        message_id = request.GET.get("inbound_message_id", "")
        inbound_message = None
        if message_id.isdigit():
            inbound_message = InboundMessage.objects.filter(
                pk=message_id,
                seller=request.user,
            ).first()
        source = Order.SOURCE_MANUAL
        if inbound_message and inbound_message.channel in (InboundMessage.WHATSAPP, InboundMessage.FACEBOOK):
            source = inbound_message.channel
        input_form = ChatOrderInputForm(initial={
            "message": inbound_message.text if inbound_message else request.GET.get("message", "")[:4000],
            "source": request.GET.get("source", source),
            "inbound_message_id": inbound_message.pk if inbound_message else "",
        })

    if request.method == "POST" and request.POST.get("action") == "confirm":
        return render(request, "product/chat_order_review.html", {
            "form": review_form,
            "item_formset": item_formset,
        })
    return render(request, "product/chat_order_input.html", {"form": input_form})


@seller_required
def seller_inbound_messages(request):
    inbound_messages = InboundMessage.objects.filter(seller=request.user)
    return render(request, "product/inbound_messages.html", {"inbound_messages": inbound_messages})


@seller_required
def simulator(request):
    form = SimulatorMessageForm(request.POST or None, initial={"channel": InboundMessage.SIMULATOR})
    if request.method == "POST" and form.is_valid():
        InboundMessage.objects.create(
            seller=request.user,
            channel=form.cleaned_data["channel"],
            sender_name=form.cleaned_data["sender_name"].strip()[:160],
            sender_phone=form.cleaned_data["sender_phone"].strip()[:30],
            text=form.cleaned_data["text"][:4000],
        )
        django_messages.success(request, _("The simulated message was added to your inbox."))
        return redirect("seller_inbound_messages")
    return render(request, "product/simulator.html", {"form": form})


@seller_required
def reply_to_inbound_message(request, message_id):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    inbound_message = get_object_or_404(InboundMessage, pk=message_id, seller=request.user)
    form = InboundReplyForm(request.POST)
    if not form.is_valid():
        django_messages.error(request, _("Enter a reply of no more than 4,000 characters."))
        return redirect("seller_inbound_messages")
    if settings.WHATSAPP_SEND_ENABLED and inbound_message.channel == InboundMessage.WHATSAPP:
        return HttpResponse("Outbound WhatsApp delivery is not configured.", status=501)
    inbound_message.reply_text = form.cleaned_data["reply_text"].strip()
    inbound_message.handled = True
    inbound_message.save(update_fields=["reply_text", "handled"])
    django_messages.success(request, _("Your reply was recorded locally."))
    return redirect("seller_inbound_messages")


@csrf_exempt
def whatsapp_webhook(request):
    if request.method == "GET":
        verify_token = settings.WHATSAPP_VERIFY_TOKEN
        if (
            request.GET.get("hub.mode") == "subscribe"
            and verify_token
            and hmac.compare_digest(
                request.GET.get("hub.verify_token", "").encode("utf-8"),
                verify_token.encode("utf-8"),
            )
            and "hub.challenge" in request.GET
        ):
            return HttpResponse(request.GET["hub.challenge"], content_type="text/plain")
        return HttpResponseForbidden("Verification failed.")
    if request.method != "POST":
        return HttpResponseNotAllowed(["GET", "POST"])

    body = request.body
    if len(body) > 1024 * 1024:
        return HttpResponseBadRequest("Request body is too large.")
    app_secret = settings.WHATSAPP_APP_SECRET
    signature = request.headers.get("X-Hub-Signature-256", "")
    expected_signature = "sha256=" + hmac.new(
        app_secret.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest() if app_secret else ""
    if not expected_signature or not hmac.compare_digest(
        signature.encode("utf-8"),
        expected_signature.encode("ascii"),
    ):
        return HttpResponseForbidden("Invalid signature.")
    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return HttpResponseBadRequest("Invalid JSON.")
    if not isinstance(payload, dict):
        return HttpResponseBadRequest("Invalid payload.")

    seller = get_user_model().objects.filter(
        username=settings.DEMO_SELLER_USERNAME,
        is_active=True,
        marketplace_profile__role=AccountProfile.SELLER,
    ).first()
    if seller is None:
        return HttpResponse("Configured seller is unavailable.", status=503)

    entries = payload.get("entry", [])
    if not isinstance(entries, list):
        return HttpResponseBadRequest("Invalid payload.")
    incoming = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        changes = entry.get("changes", [])
        if not isinstance(changes, list):
            continue
        for change in changes:
            if not isinstance(change, dict):
                continue
            value = change.get("value", {})
            if not isinstance(value, dict):
                continue
            contact_names = {}
            contacts = value.get("contacts", [])
            if not isinstance(contacts, list):
                contacts = []
            for contact in contacts:
                if isinstance(contact, dict):
                    profile = contact.get("profile", {})
                    if isinstance(profile, dict) and isinstance(contact.get("wa_id"), str):
                        contact_names[contact["wa_id"]] = profile.get("name", "")
            messages = value.get("messages", [])
            if not isinstance(messages, list):
                continue
            for message in messages:
                if not isinstance(message, dict) or message.get("type") != "text":
                    continue
                text_data = message.get("text", {})
                sender_phone = message.get("from", "")
                text = text_data.get("body", "") if isinstance(text_data, dict) else ""
                if not isinstance(text, str) or not text.strip():
                    continue
                if not isinstance(sender_phone, str):
                    sender_phone = ""
                incoming.append(InboundMessage(
                    seller=seller,
                    channel=InboundMessage.WHATSAPP,
                    sender_name=str(contact_names.get(sender_phone, ""))[:160],
                    sender_phone=sender_phone[:30],
                    text=text[:4000],
                ))
    if incoming:
        InboundMessage.objects.bulk_create(incoming)
    return JsonResponse({"status": "ok"})


@seller_required
def product_create(request):
    form = ProductForm(request.POST or None, request.FILES or None, seller=request.user)
    if request.method == "POST" and form.is_valid():
        product = form.save(commit=False)
        product.seller = request.user
        product.save()
        django_messages.success(request, _("Your product is now listed."))
        return redirect("seller_dashboard")
    return render(request, "product/product_form.html", {"form": form, "heading": _("Add a product")})


@seller_required
def product_edit(request, product_id):
    product = get_object_or_404(Product, pk=product_id, seller=request.user)
    form = ProductForm(request.POST or None, request.FILES or None, instance=product, seller=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        django_messages.success(request, _("Your product was updated."))
        return redirect("seller_dashboard")
    return render(request, "product/product_form.html", {
        "form": form,
        "heading": _("Edit product"),
        "product": product,
        "post_options": PostOptionsForm(),
    })


@seller_required
def product_generate_post(request, product_id):
    if request.method != "POST":
        return HttpResponseForbidden()
    product = get_object_or_404(Product, pk=product_id, seller=request.user)
    post_options = PostOptionsForm()
    post_draft = None
    post_save_form = None

    if request.POST.get("action") == "generate":
        post_options = PostOptionsForm(request.POST)
        if post_options.is_valid():
            language = post_options.cleaned_data["language"]
            try:
                post_draft = generate_facebook_post(
                    product,
                    language,
                    post_options.cleaned_data["tone"],
                )
            except (AIUnavailable, AIInvalidOutput):
                post_options.add_error(None, _("AI post generation is unavailable. Try again later."))
            else:
                post_options = PostOptionsForm(initial={
                    "language": language,
                    "tone": post_options.cleaned_data["tone"],
                })
                post_save_form = GeneratedPostSaveForm(initial={
                    "text": post_draft,
                    "language": language,
                })
    elif request.POST.get("action") == "save":
        post_save_form = GeneratedPostSaveForm(request.POST)
        if post_save_form.is_valid():
            GeneratedPost.objects.create(
                product=product,
                text=post_save_form.cleaned_data["text"],
                language=post_save_form.cleaned_data["language"],
            )
            django_messages.success(request, _("Your Facebook post draft was saved."))
            return redirect("product_edit", product_id=product.pk)
        post_draft = request.POST.get("text", "")[:5000]
    else:
        return HttpResponseForbidden()

    return render(request, "product/product_form.html", {
        "form": ProductForm(instance=product, seller=request.user),
        "heading": "Edit product",
        "product": product,
        "post_options": post_options,
        "post_draft": post_draft,
        "post_save_form": post_save_form,
    })


@seller_required
def product_archive(request, product_id):
    if request.method != "POST":
        return HttpResponseForbidden()
    product = get_object_or_404(Product, pk=product_id, seller=request.user)
    product.is_active = False
    product.save(update_fields=["is_active", "updated_at"])
    django_messages.success(request, _("Your product is no longer visible in the marketplace."))
    return redirect("seller_dashboard")


@buyer_required
def start_conversation(request, product_id):
    if request.method != "POST":
        return HttpResponseForbidden()
    product = get_object_or_404(_available_products(), pk=product_id)
    if product.seller_id == request.user.pk:
        return HttpResponseForbidden("You cannot message yourself about your own product.")
    conversation, _ = Conversation.objects.get_or_create(
        buyer=request.user,
        seller=product.seller,
        product=product,
    )
    return redirect("conversation_detail", conversation_id=conversation.pk)


@login_required
def inbox(request):
    conversations = Conversation.objects.filter(
        Q(buyer=request.user) | Q(seller=request.user),
    ).select_related("buyer", "seller", "product").prefetch_related("messages")
    return render(request, "product/inbox.html", {"conversations": conversations})


@login_required
def conversation_detail(request, conversation_id):
    conversation = get_object_or_404(
        Conversation.objects.filter(Q(buyer=request.user) | Q(seller=request.user)).select_related(
            "buyer", "seller", "product",
        ),
        pk=conversation_id,
    )
    form = MessageForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        message = form.save(commit=False)
        message.conversation = conversation
        message.sender = request.user
        message.save()
        conversation.updated_at = timezone.now()
        conversation.save(update_fields=["updated_at"])
        return redirect("conversation_detail", conversation_id=conversation.pk)
    message_list = conversation.messages.select_related("sender")
    return render(request, "product/conversation.html", {
        "conversation": conversation,
        "message_list": message_list,
        "form": form,
    })


@seller_required
def suggest_reply(request, conversation_id):
    if request.method != "POST":
        return HttpResponseForbidden()
    conversation = get_object_or_404(
        Conversation.objects.filter(seller=request.user).select_related("product", "buyer"),
        pk=conversation_id,
    )
    try:
        record_reply_suggestion(request.user)
    except ReplyRateLimitExceeded:
        django_messages.error(request, _("Reply suggestions are limited to 20 per seller per hour."))
        return redirect("conversation_detail", conversation_id=conversation.pk)
    try:
        suggestion = generate_reply_suggestion(conversation)
    except (AIUnavailable, AIInvalidOutput):
        django_messages.error(
            request,
            _("AI reply suggestion is unavailable. You can write a reply yourself."),
        )
        return redirect("conversation_detail", conversation_id=conversation.pk)

    return render(request, "product/conversation.html", {
        "conversation": conversation,
        "message_list": conversation.messages.select_related("sender"),
        "form": MessageForm(initial={"body": suggestion}),
        "suggestion": suggestion,
    })
