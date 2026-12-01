from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class AccountProfile(models.Model):
    BUYER = "buyer"
    SELLER = "seller"
    ROLE_CHOICES = [(BUYER, _("Buyer")), (SELLER, _("Seller"))]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="marketplace_profile")
    role = models.CharField(max_length=10, choices=ROLE_CHOICES)
    phone = models.CharField(max_length=30)
    store_name = models.CharField(max_length=120, blank=True)
    national_id_number = models.CharField(max_length=17, unique=True, null=True, blank=True)
    email_normalized = models.EmailField(max_length=254, unique=True, null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if self.user_id:
            self.email_normalized = self.user.email.strip().casefold() or None
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.user.get_username()} ({self.get_role_display()})"


class Product(models.Model):
    CATEGORY_CHOICES = [
        ("Clothing", _("Clothing")),
        ("Home", _("Home")),
        ("Accessories", _("Accessories")),
        ("Electronics", _("Electronics")),
        ("Other", _("Other")),
    ]

    seller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="marketplace_products")
    name = models.CharField(max_length=160)
    description = models.TextField()
    category = models.CharField(max_length=30, choices=CATEGORY_CHOICES, default="Other")
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    stock = models.PositiveIntegerField(default=0)
    live_code = models.CharField(max_length=24, blank=True)
    image = models.FileField(
        upload_to="products/images/",
        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"])],
    )
    video = models.FileField(
        upload_to="products/videos/",
        blank=True,
        validators=[FileExtensionValidator(["mp4", "webm", "mov"])],
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["seller", "live_code"],
                condition=~models.Q(live_code=""),
                name="unique_seller_nonblank_live_code",
            ),
        ]

    def clean(self):
        super().clean()
        if self.image and self.image.size > 5 * 1024 * 1024:
            from django.core.exceptions import ValidationError

            raise ValidationError({"image": "Product images must be 5 MB or smaller."})
        if self.video and self.video.size > 50 * 1024 * 1024:
            from django.core.exceptions import ValidationError

            raise ValidationError({"video": "Product videos must be 50 MB or smaller."})

    def __str__(self):
        return self.name


class GeneratedPost(models.Model):
    LANGUAGE_BN = "bn"
    LANGUAGE_EN = "en"
    LANGUAGE_BOTH = "both"
    LANGUAGE_CHOICES = [
        (LANGUAGE_BN, _("Bangla")),
        (LANGUAGE_EN, _("English")),
        (LANGUAGE_BOTH, _("Bangla and English")),
    ]

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="generated_posts")
    text = models.TextField(max_length=5000)
    language = models.CharField(max_length=8, choices=LANGUAGE_CHOICES)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Post draft for {self.product.name} ({self.get_language_display()})"


class AIReplyUsage(models.Model):
    seller = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="marketplace_ai_reply_usage",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["seller", "created_at"])]


class PaymentSettings(models.Model):
    bkash_number = models.CharField(max_length=30, blank=True)
    rocket_number = models.CharField(max_length=30, blank=True)
    cash_on_delivery_enabled = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Marketplace payment settings"
        verbose_name_plural = "Marketplace payment settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        settings_obj, _ = cls.objects.get_or_create(pk=1)
        return settings_obj

    def __str__(self):
        return "Marketplace payment settings"


class Order(models.Model):
    BKASH = "bkash"
    ROCKET = "rocket"
    COD = "cod"
    PAYMENT_METHOD_CHOICES = [
        (BKASH, _("bKash")),
        (ROCKET, _("Rocket")),
        (COD, _("Cash on delivery")),
    ]
    PENDING = "pending"
    CONFIRMED = "confirmed"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"
    RETURNED = "returned"
    STATUS_CHOICES = [
        (PENDING, _("Pending review")),
        (CONFIRMED, _("Confirmed")),
        (SHIPPED, _("Shipped")),
        (DELIVERED, _("Delivered")),
        (CANCELLED, _("Cancelled")),
        (RETURNED, _("Returned")),
    ]
    PAYMENT_PENDING = "pending"
    PAYMENT_REVIEW = "review"
    PAYMENT_PAID = "paid"
    PAYMENT_STATUS_CHOICES = [
        (PAYMENT_PENDING, _("Awaiting payment")),
        (PAYMENT_REVIEW, _("Awaiting admin verification")),
        (PAYMENT_PAID, _("Paid / collected")),
    ]

    SOURCE_WEB = "web"
    SOURCE_WHATSAPP = "whatsapp"
    SOURCE_FACEBOOK = "facebook"
    SOURCE_MANUAL = "manual"
    SOURCE_CHOICES = [
        (SOURCE_WEB, _("Web")),
        (SOURCE_WHATSAPP, _("WhatsApp")),
        (SOURCE_FACEBOOK, _("Facebook")),
        (SOURCE_MANUAL, _("Manual")),
    ]

    buyer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="marketplace_orders",
        null=True,
        blank=True,
    )
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES, default=SOURCE_WEB)
    recipient_name = models.CharField(max_length=160)
    phone = models.CharField(max_length=30)
    delivery_address = models.TextField()
    payment_method = models.CharField(max_length=10, choices=PAYMENT_METHOD_CHOICES)
    payment_status = models.CharField(max_length=10, choices=PAYMENT_STATUS_CHOICES, default=PAYMENT_PENDING)
    payment_reference = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=PENDING)
    courier_name = models.CharField(max_length=100, blank=True)
    tracking_id = models.CharField(max_length=100, blank=True)
    shipped_at = models.DateTimeField(null=True, blank=True)
    item_subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    platform_commission = models.DecimalField(max_digits=12, decimal_places=2)
    delivery_fee = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0.00"))
    courier_share = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0.00"))
    delivery_platform_fee = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0.00"))
    total = models.DecimalField(max_digits=12, decimal_places=2)
    admin_note = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    stock_restored_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["-created_at"]

    def clean(self):
        super().clean()
        if self.payment_method in (self.BKASH, self.ROCKET) and self.payment_status in (
            self.PAYMENT_REVIEW,
            self.PAYMENT_PAID,
        ) and not self.payment_reference:
            raise ValidationError({"payment_reference": "A mobile-wallet transaction ID is required."})
        if self.status == self.DELIVERED and self.payment_status != self.PAYMENT_PAID:
            raise ValidationError({"payment_status": "Mark payment collected before marking an order delivered."})

    def __str__(self):
        customer = self.buyer.get_username() if self.buyer_id else self.recipient_name
        return f"Order #{self.pk} — {customer}"


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True, blank=True, related_name="sold_items")
    seller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="marketplace_sales")
    product_name = models.CharField(max_length=160)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])

    @property
    def line_total(self):
        return self.unit_price * self.quantity

    def __str__(self):
        return f"{self.product_name} × {self.quantity}"


class SellerSettlement(models.Model):
    PENDING = "pending"
    PAID = "paid"
    VOID = "void"
    PAYOUT_STATUS_CHOICES = [
        (PENDING, _("Pending payout")),
        (PAID, _("Paid to seller")),
        (VOID, _("Voided")),
    ]

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="settlements")
    seller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="marketplace_settlements")
    product_subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    commission = models.DecimalField(max_digits=12, decimal_places=2)
    seller_amount = models.DecimalField(max_digits=12, decimal_places=2)
    payout_status = models.CharField(max_length=10, choices=PAYOUT_STATUS_CHOICES, default=PENDING)
    payout_reference = models.CharField(max_length=100, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["order", "seller"], name="unique_order_seller_settlement"),
        ]
        ordering = ["-updated_at"]

    def clean(self):
        super().clean()
        if self.payout_status == self.PAID and (
            self.order.status != Order.DELIVERED or self.order.payment_status != Order.PAYMENT_PAID
        ):
            raise ValidationError("Seller payouts are allowed only after delivery and payment collection.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Order #{self.order_id} — {self.seller}"


class Conversation(models.Model):
    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="buyer_conversations")
    seller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="seller_conversations")
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True, blank=True, related_name="conversations")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["buyer", "seller", "product"],
                name="unique_marketplace_conversation",
            ),
        ]
        ordering = ["-updated_at"]

    def __str__(self):
        return f"Conversation #{self.pk}"


class ConversationMessage(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="marketplace_messages")
    body = models.TextField(max_length=4000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class InboundMessage(models.Model):
    WHATSAPP = "whatsapp"
    FACEBOOK = "facebook"
    SIMULATOR = "simulator"
    CHANNEL_CHOICES = [
        (WHATSAPP, _("WhatsApp")),
        (FACEBOOK, _("Facebook")),
        (SIMULATOR, _("Simulator")),
    ]

    seller = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="inbound_messages",
    )
    channel = models.CharField(max_length=10, choices=CHANNEL_CHOICES)
    sender_name = models.CharField(max_length=160, blank=True)
    sender_phone = models.CharField(max_length=30, blank=True)
    text = models.TextField(max_length=4000)
    reply_text = models.TextField(max_length=4000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    handled = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["seller", "created_at"])]

    def __str__(self):
        return f"{self.get_channel_display()} message #{self.pk} for {self.seller}"


class Complaint(models.Model):
    OPEN = "open"
    REVIEWING = "reviewing"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"
    STATUS_CHOICES = [
        (OPEN, _("Open")),
        (REVIEWING, _("Under review")),
        (RESOLVED, _("Resolved")),
        (DISMISSED, _("Dismissed")),
    ]

    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="marketplace_complaints")
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="complaints")
    subject = models.CharField(max_length=160)
    details = models.TextField(max_length=5000)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=OPEN)
    admin_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Complaint #{self.pk}: {self.subject}"
