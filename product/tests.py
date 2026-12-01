from decimal import Decimal
import tempfile

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from .models import (
    AccountProfile,
    Complaint,
    Conversation,
    Order,
    OrderItem,
    PaymentSettings,
    Product,
    SellerSettlement,
)


class MarketplaceFlowTests(TestCase):
    def setUp(self):
        self.media_dir = tempfile.TemporaryDirectory()
        media_settings = override_settings(MEDIA_ROOT=self.media_dir.name)
        media_settings.enable()
        self.addCleanup(self.media_dir.cleanup)
        self.addCleanup(media_settings.disable)
        self.buyer = User.objects.create_user(username="buyer", password="safe-test-password")
        AccountProfile.objects.create(user=self.buyer, role=AccountProfile.BUYER, phone="01700000000")
        self.seller = User.objects.create_user(username="seller", password="safe-test-password")
        AccountProfile.objects.create(
            user=self.seller,
            role=AccountProfile.SELLER,
            phone="01800000000",
            store_name="Local Goods",
        )
        self.product = Product.objects.create(
            seller=self.seller,
            name="Everyday bag",
            description="A durable everyday bag.",
            category="Accessories",
            price=Decimal("1000.00"),
            image=SimpleUploadedFile("bag.jpg", b"test-image", content_type="image/jpeg"),
        )

    def test_cod_order_records_commission_and_delivery_split(self):
        self.client.force_login(self.buyer)
        session = self.client.session
        session["marketplace_cart"] = {str(self.product.pk): 2}
        session.save()

        response = self.client.post("/checkout/", {
            "recipient_name": "Buyer",
            "phone": "01700000000",
            "delivery_address": "Dhaka, Bangladesh",
            "payment_method": Order.COD,
            "payment_reference": "",
        })

        self.assertRedirects(response, "/orders/1/")
        order = Order.objects.get()
        self.assertEqual(order.item_subtotal, Decimal("2000.00"))
        self.assertEqual(order.platform_commission, Decimal("50.00"))
        self.assertEqual(order.delivery_fee, Decimal("50.00"))
        self.assertEqual(order.courier_share, Decimal("47.00"))
        self.assertEqual(order.delivery_platform_fee, Decimal("3.00"))
        self.assertEqual(order.total, Decimal("2050.00"))
        settlement = SellerSettlement.objects.get(order=order, seller=self.seller)
        self.assertEqual(settlement.seller_amount, Decimal("1950.00"))
        self.assertEqual(OrderItem.objects.get(order=order).quantity, 2)

    def test_wallet_order_requires_reference_and_waits_for_admin_verification(self):
        PaymentSettings.objects.create(bkash_number="01711111111")
        self.client.force_login(self.buyer)
        session = self.client.session
        session["marketplace_cart"] = {str(self.product.pk): 1}
        session.save()

        response = self.client.post("/checkout/", {
            "recipient_name": "Buyer",
            "phone": "01700000000",
            "delivery_address": "Dhaka, Bangladesh",
            "payment_method": Order.BKASH,
            "payment_reference": "TXN-123",
        })

        self.assertEqual(response.status_code, 302)
        order = Order.objects.get()
        self.assertEqual(order.payment_reference, "TXN-123")
        self.assertEqual(order.payment_status, Order.PAYMENT_REVIEW)
        self.assertEqual(order.delivery_fee, Decimal("0.00"))

    def test_seller_payout_cannot_be_marked_paid_before_delivery_and_collection(self):
        order = Order.objects.create(
            buyer=self.buyer,
            recipient_name="Buyer",
            phone="01700000000",
            delivery_address="Dhaka, Bangladesh",
            payment_method=Order.COD,
            item_subtotal=Decimal("1000.00"),
            platform_commission=Decimal("25.00"),
            delivery_fee=Decimal("50.00"),
            courier_share=Decimal("47.00"),
            delivery_platform_fee=Decimal("3.00"),
            total=Decimal("1050.00"),
        )
        settlement = SellerSettlement.objects.create(
            order=order,
            seller=self.seller,
            product_subtotal=Decimal("1000.00"),
            commission=Decimal("25.00"),
            seller_amount=Decimal("975.00"),
        )
        settlement.payout_status = SellerSettlement.PAID
        with self.assertRaises(ValidationError):
            settlement.save()

    def test_buyer_cannot_open_seller_dashboard(self):
        self.client.force_login(self.buyer)
        response = self.client.get("/seller/")
        self.assertEqual(response.status_code, 403)

    def test_buyer_product_detail_and_checkout_pages_render(self):
        self.client.force_login(self.buyer)
        response = self.client.get(f"/product/{self.product.pk}/")
        self.assertContains(response, "Everyday bag")
        session = self.client.session
        session["marketplace_cart"] = {str(self.product.pk): 1}
        session.save()
        response = self.client.get("/checkout/")
        self.assertContains(response, "Cash-on-delivery fee")
        self.assertContains(response, "Place order")

    def test_seller_cannot_edit_another_sellers_product(self):
        another_seller = User.objects.create_user(username="other-seller", password="safe-test-password")
        AccountProfile.objects.create(
            user=another_seller,
            role=AccountProfile.SELLER,
            phone="01900000000",
            store_name="Another Shop",
        )
        self.client.force_login(another_seller)
        response = self.client.get(f"/seller/products/{self.product.pk}/edit/")
        self.assertEqual(response.status_code, 404)

    def test_buyer_can_message_seller_and_submit_order_complaint(self):
        self.client.force_login(self.buyer)
        response = self.client.post(f"/messages/start/{self.product.pk}/")
        conversation = Conversation.objects.get()
        self.assertRedirects(response, f"/messages/{conversation.pk}/")
        response = self.client.post(f"/messages/{conversation.pk}/", {"body": "Is this available?"})
        self.assertRedirects(response, f"/messages/{conversation.pk}/")
        self.assertContains(self.client.get(f"/messages/{conversation.pk}/"), "Is this available?")

        order = Order.objects.create(
            buyer=self.buyer,
            recipient_name="Buyer",
            phone="01700000000",
            delivery_address="Dhaka, Bangladesh",
            payment_method=Order.COD,
            item_subtotal=Decimal("1000.00"),
            platform_commission=Decimal("25.00"),
            delivery_fee=Decimal("50.00"),
            courier_share=Decimal("47.00"),
            delivery_platform_fee=Decimal("3.00"),
            total=Decimal("1050.00"),
        )
        response = self.client.post(f"/orders/{order.pk}/complaint/", {
            "subject": "Item arrived damaged",
            "details": "The package was damaged when it arrived.",
        })
        self.assertRedirects(response, f"/orders/{order.pk}/")
        self.assertEqual(Complaint.objects.get(order=order).status, Complaint.OPEN)

    def test_buyer_registration_creates_buyer_role(self):
        response = self.client.post("/register/buyer/", {
            "username": "Customer @ Home",
            "email": "buyer@example.test",
            "phone": "01600000000",
            "password1": "abcdefgh",
            "password2": "abcdefgh",
        })
        self.assertEqual(response.status_code, 302)
        profile = AccountProfile.objects.get(user__username="customer @ home")
        self.assertEqual(profile.role, AccountProfile.BUYER)
        self.assertIsNone(profile.national_id_number)
        self.assertEqual(profile.store_name, "")
        self.client.logout()
        response = self.client.post("/login/", {
            "username": "CUSTOMER @ HOME",
            "password": "abcdefgh",
        })
        self.assertEqual(response.status_code, 302)

    def test_registration_rejects_reused_username_or_email_without_extra_password_rules(self):
        response = self.client.post("/register/buyer/", {
            "username": "Buyer Name!",
            "email": "buyer@example.test",
            "phone": "01600000000",
            "password1": "abcdefgh",
            "password2": "abcdefgh",
        })
        self.assertEqual(response.status_code, 302)
        self.client.logout()
        response = self.client.post("/register/buyer/", {
            "username": "BUYER NAME!",
            "email": "another@example.test",
            "phone": "01600000001",
            "password1": "abcdefgh",
            "password2": "abcdefgh",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This username is already in use.")
        response = self.client.post("/register/buyer/", {
            "username": "different-user",
            "email": "BUYER@example.test",
            "phone": "01600000002",
            "password1": "abcdefgh",
            "password2": "abcdefgh",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "An account with this email address already exists.")
        response = self.client.post("/register/buyer/", {
            "username": "short-password-user",
            "email": "short@example.test",
            "phone": "01600000003",
            "password1": "short7",
            "password2": "short7",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your password must contain at least 8 characters.")

    def test_seller_can_register_and_publish_a_product(self):
        registration_data = {
            "username": "new-seller",
            "email": "seller@example.test",
            "phone": "01500000000",
            "store_name": "Dhaka Studio",
            "password1": "abcdefgh",
            "password2": "abcdefgh",
        }
        response = self.client.post("/register/seller/", registration_data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "A national ID card number is required")
        registration_data["national_id_number"] = "1234567890"
        response = self.client.post("/register/seller/", registration_data)
        self.assertRedirects(response, "/seller/")
        seller_profile = AccountProfile.objects.get(user__username="new-seller")
        self.assertEqual(seller_profile.role, AccountProfile.SELLER)
        self.assertEqual(seller_profile.national_id_number, "1234567890")
        self.assertEqual(seller_profile.store_name, "Dhaka Studio")

        response = self.client.post("/seller/products/add/", {
            "name": "Handmade bowl",
            "category": "Home",
            "description": "A locally made ceramic bowl.",
            "price": "250.00",
            "image": SimpleUploadedFile("bowl.jpg", b"test-image", content_type="image/jpeg"),
        })
        self.assertRedirects(response, "/seller/")
        self.assertContains(self.client.get("/"), "Handmade bowl")
