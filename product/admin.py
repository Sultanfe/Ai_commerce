from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User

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
from .services import cancel_order

admin.site.unregister(User)


@admin.action(description="Disable selected buyer and seller accounts")
def disable_marketplace_accounts(modeladmin, request, queryset):
    eligible = queryset.filter(is_superuser=False, is_staff=False)
    count = eligible.update(is_active=False)
    modeladmin.message_user(request, f"Disabled {count} marketplace account(s).", messages.SUCCESS)


@admin.register(User)
class MarketplaceUserAdmin(UserAdmin):
    list_display = ("username", "email", "is_active", "is_staff", "is_superuser")
    actions = [disable_marketplace_accounts]

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        profile = AccountProfile.objects.filter(user=obj).first()
        if profile:
            profile.save(update_fields=["email_normalized"])


@admin.register(AccountProfile)
class AccountProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "role", "phone", "store_name", "created_at")
    list_filter = ("role",)
    search_fields = ("user__username", "user__email", "phone", "store_name")
    exclude = ("national_id_number",)
    readonly_fields = ("created_at", "masked_national_id_number")

    @admin.display(description="National ID (last 3 digits)")
    def masked_national_id_number(self, obj):
        if not obj.national_id_number:
            return "Not provided"
        return "*" * max(0, len(obj.national_id_number) - 3) + obj.national_id_number[-3:]


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "seller", "category", "live_code", "price", "is_active", "created_at")
    list_filter = ("category", "is_active", "created_at")
    search_fields = ("name", "description", "live_code", "seller__username")
    list_editable = ("is_active",)
    readonly_fields = ("created_at", "updated_at")


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    can_delete = False
    readonly_fields = ("product", "seller", "product_name", "unit_price", "quantity")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        "id", "buyer", "source", "payment_method", "payment_status", "status",
        "courier_name", "tracking_id", "shipped_at",
        "item_subtotal", "platform_commission", "delivery_fee", "total", "created_at",
    )
    list_filter = ("status", "payment_status", "payment_method", "created_at")
    search_fields = ("=id", "buyer__username", "recipient_name", "phone", "payment_reference")
    readonly_fields = (
        "buyer", "recipient_name", "phone", "delivery_address", "payment_method",
        "payment_reference", "item_subtotal", "platform_commission", "delivery_fee",
        "courier_share", "delivery_platform_fee", "total", "created_at",
        "courier_name", "tracking_id", "shipped_at",
    )
    fields = (
        "buyer", "recipient_name", "phone", "delivery_address", "payment_method",
        "payment_status", "payment_reference", "status", "item_subtotal",
        "platform_commission", "delivery_fee", "courier_share", "delivery_platform_fee",
        "total", "admin_note", "created_at",
        "courier_name", "tracking_id", "shipped_at",
    )
    inlines = [OrderItemInline]

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if obj.status == Order.CANCELLED:
            cancel_order(obj.pk)

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if obj and obj.stock_restored_at:
            return (*fields, "status")
        return fields


@admin.register(SellerSettlement)
class SellerSettlementAdmin(admin.ModelAdmin):
    list_display = ("order", "seller", "product_subtotal", "commission", "seller_amount", "payout_status")
    list_filter = ("payout_status",)
    search_fields = ("=order__id", "seller__username", "payout_reference")
    readonly_fields = ("order", "seller", "product_subtotal", "commission", "seller_amount", "updated_at")
    fields = (
        "order", "seller", "product_subtotal", "commission", "seller_amount",
        "payout_status", "payout_reference", "updated_at",
    )


@admin.register(Complaint)
class ComplaintAdmin(admin.ModelAdmin):
    list_display = ("id", "subject", "buyer", "order", "status", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("subject", "details", "buyer__username", "=order__id")
    readonly_fields = ("buyer", "order", "subject", "details", "created_at", "updated_at")
    fields = ("buyer", "order", "subject", "details", "status", "admin_notes", "created_at", "updated_at")


@admin.register(PaymentSettings)
class PaymentSettingsAdmin(admin.ModelAdmin):
    fieldsets = (
        ("Mobile wallet payment instructions", {
            "fields": ("bkash_number", "rocket_number"),
            "description": "Set the marketplace merchant numbers. Buyers submit a transaction ID; verify it before marking an order paid.",
        }),
        ("Delivery", {"fields": ("cash_on_delivery_enabled",)}),
    )

    def has_add_permission(self, request):
        return not PaymentSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("id", "buyer", "seller", "product", "updated_at")
    search_fields = ("buyer__username", "seller__username", "product__name")
    readonly_fields = ("buyer", "seller", "product", "created_at", "updated_at")


@admin.register(ConversationMessage)
class ConversationMessageAdmin(admin.ModelAdmin):
    list_display = ("conversation", "sender", "created_at")
    search_fields = ("body", "sender__username")
    readonly_fields = ("conversation", "sender", "body", "created_at")


@admin.register(GeneratedPost)
class GeneratedPostAdmin(admin.ModelAdmin):
    list_display = ("product", "language", "created_at")
    list_filter = ("language", "created_at")
    search_fields = ("product__name", "text")
    readonly_fields = ("product", "text", "language", "created_at")


@admin.register(InboundMessage)
class InboundMessageAdmin(admin.ModelAdmin):
    list_display = ("id", "seller", "channel", "sender_name", "sender_phone", "handled", "created_at")
    list_filter = ("channel", "handled", "created_at")
    search_fields = ("seller__username", "sender_name", "sender_phone")
    readonly_fields = ("seller", "channel", "sender_name", "sender_phone", "text", "reply_text", "created_at")
    fields = ("seller", "channel", "sender_name", "sender_phone", "text", "reply_text", "handled", "created_at")
