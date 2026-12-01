from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from django.contrib import messages as django_messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import timezone

from .decorators import buyer_required, seller_required
from .forms import (
    CheckoutForm,
    ComplaintForm,
    MarketplaceAuthenticationForm,
    MessageForm,
    ProductForm,
    RegistrationForm,
)
from .models import (
    AccountProfile,
    Complaint,
    Conversation,
    ConversationMessage,
    Order,
    OrderItem,
    PaymentSettings,
    Product,
    SellerSettlement,
)

COMMISSION_RATE = Decimal("0.025")
COD_FEE = Decimal("50.00")
COD_COURIER_SHARE = Decimal("47.00")
COD_PLATFORM_SHARE = Decimal("3.00")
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
        django_messages.success(request, "Your account is ready.")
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
    cart[key] = min(int(cart.get(key, 0)) + 1, MAX_CART_QUANTITY)
    request.session["marketplace_cart"] = cart
    django_messages.success(request, f"{product.name} was added to your cart.")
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
        cart[key] = min(quantity, MAX_CART_QUANTITY)
    request.session["marketplace_cart"] = cart
    return redirect("cart")


@buyer_required
def checkout(request):
    rows, subtotal = _cart_rows(request)
    if not rows:
        django_messages.info(request, "Add an available product before checkout.")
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
        commission_total = Decimal("0.00")
        seller_fees = {
            seller.pk: (seller_subtotal * COMMISSION_RATE).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            for seller, seller_subtotal in seller_subtotals.items()
        }
        commission_total = sum(seller_fees.values(), Decimal("0.00"))
        delivery_fee = COD_FEE if method == Order.COD else Decimal("0.00")
        courier_share = COD_COURIER_SHARE if method == Order.COD else Decimal("0.00")
        delivery_platform_fee = COD_PLATFORM_SHARE if method == Order.COD else Decimal("0.00")

        with transaction.atomic():
            order = Order.objects.create(
                buyer=request.user,
                recipient_name=form.cleaned_data["recipient_name"],
                phone=form.cleaned_data["phone"],
                delivery_address=form.cleaned_data["delivery_address"],
                payment_method=method,
                payment_status=Order.PAYMENT_REVIEW if method != Order.COD else Order.PAYMENT_PENDING,
                payment_reference=form.cleaned_data["payment_reference"].strip(),
                item_subtotal=subtotal,
                platform_commission=commission_total,
                delivery_fee=delivery_fee,
                courier_share=courier_share,
                delivery_platform_fee=delivery_platform_fee,
                total=subtotal + delivery_fee,
            )
            for row in rows:
                product = row["product"]
                OrderItem.objects.create(
                    order=order,
                    product=product,
                    seller=product.seller,
                    product_name=product.name,
                    unit_price=product.price,
                    quantity=row["quantity"],
                )
            for seller, seller_subtotal in seller_subtotals.items():
                fee = seller_fees[seller.pk]
                SellerSettlement.objects.create(
                    order=order,
                    seller=seller,
                    product_subtotal=seller_subtotal,
                    commission=fee,
                    seller_amount=seller_subtotal - fee,
                )

        request.session["marketplace_cart"] = {}
        django_messages.success(request, "Your order was submitted. Mobile-wallet payments require admin verification.")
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
        django_messages.success(request, "Your complaint was sent to the marketplace admin.")
        return redirect("order_detail", order_id=order.pk)
    return render(request, "product/complaint_form.html", {"form": form, "order": order})


@seller_required
def seller_dashboard(request):
    products = Product.objects.filter(seller=request.user).order_by("-created_at")
    seller_orders = Order.objects.filter(items__seller=request.user).distinct().prefetch_related("items", "settlements")
    settlements = SellerSettlement.objects.filter(seller=request.user).select_related("order")
    return render(request, "product/seller_dashboard.html", {
        "products": products,
        "orders": seller_orders,
        "settlements": settlements,
    })


@seller_required
def product_create(request):
    form = ProductForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        product = form.save(commit=False)
        product.seller = request.user
        product.save()
        django_messages.success(request, "Your product is now listed.")
        return redirect("seller_dashboard")
    return render(request, "product/product_form.html", {"form": form, "heading": "Add a product"})


@seller_required
def product_edit(request, product_id):
    product = get_object_or_404(Product, pk=product_id, seller=request.user)
    form = ProductForm(request.POST or None, request.FILES or None, instance=product)
    if request.method == "POST" and form.is_valid():
        form.save()
        django_messages.success(request, "Your product was updated.")
        return redirect("seller_dashboard")
    return render(request, "product/product_form.html", {"form": form, "heading": "Edit product"})


@seller_required
def product_archive(request, product_id):
    if request.method != "POST":
        return HttpResponseForbidden()
    product = get_object_or_404(Product, pk=product_id, seller=request.user)
    product.is_active = False
    product.save(update_fields=["is_active", "updated_at"])
    django_messages.success(request, "Your product is no longer visible in the marketplace.")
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
