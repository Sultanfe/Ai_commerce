from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MinValueValidator
from django.db import models
from django.utils import timezone


class AccountProfile(models.Model):
    BUYER = "buyer"
    SELLER = "seller"
    ROLE_CHOICES = [(BUYER, "Buyer"), (SELLER, "Seller")]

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
        ("Clothing", "Clothing"),
        ("Home", "Home"),
        ("Accessories", "Accessories"),
        ("Electronics", "Electronics"),
        ("Other", "Other"),
    ]

    seller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="marketplace_products")
    name = models.CharField(max_length=160)
    description = models.TextField()
    category = models.CharField(max_length=30, choices=CATEGORY_CHOICES, default="Other")
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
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
        (BKASH, "bKash"),
        (ROCKET, "Rocket"),
        (COD, "Cash on delivery"),
    ]
    PENDING = "pending"
    CONFIRMED = "confirmed"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (PENDING, "Pending review"),
        (CONFIRMED, "Confirmed"),
        (SHIPPED, "Shipped"),
        (DELIVERED, "Delivered"),
        (CANCELLED, "Cancelled"),
    ]
    PAYMENT_PENDING = "pending"
    PAYMENT_REVIEW = "review"
    PAYMENT_PAID = "paid"
    PAYMENT_STATUS_CHOICES = [
        (PAYMENT_PENDING, "Awaiting payment"),
        (PAYMENT_REVIEW, "Awaiting admin verification"),
        (PAYMENT_PAID, "Paid / collected"),
    ]

    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="marketplace_orders")
    recipient_name = models.CharField(max_length=160)
    phone = models.CharField(max_length=30)
    delivery_address = models.TextField()
    payment_method = models.CharField(max_length=10, choices=PAYMENT_METHOD_CHOICES)
    payment_status = models.CharField(max_length=10, choices=PAYMENT_STATUS_CHOICES, default=PAYMENT_PENDING)
    payment_reference = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=PENDING)
    item_subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    platform_commission = models.DecimalField(max_digits=12, decimal_places=2)
    delivery_fee = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0.00"))
    courier_share = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0.00"))
    delivery_platform_fee = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0.00"))
    total = models.DecimalField(max_digits=12, decimal_places=2)
    admin_note = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)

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
        return f"Order #{self.pk} — {self.buyer}"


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
        (PENDING, "Pending payout"),
        (PAID, "Paid to seller"),
        (VOID, "Voided"),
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


class Complaint(models.Model):
    OPEN = "open"
    REVIEWING = "reviewing"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"
    STATUS_CHOICES = [
        (OPEN, "Open"),
        (REVIEWING, "Under review"),
        (RESOLVED, "Resolved"),
        (DISMISSED, "Dismissed"),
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
