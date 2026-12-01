from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files import File
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError

from product.models import AccountProfile, InboundMessage, Product


DEMO_PASSWORD = "DemoOnly-Change-Me-123!"

DEMO_PRODUCTS = [
    ("Jamdani Cotton Saree", "Lightweight cotton saree with a Jamdani-inspired woven pattern.", "Clothing", "2200.00", 5, "101", "demo-product-01.png"),
    ("Jute Tote Bag", "Reusable handwoven jute tote bag for everyday errands.", "Accessories", "650.00", 12, "102", "demo-product-02.png"),
    ("Nakshi Kantha", "Soft cotton kantha throw with colorful traditional embroidery.", "Home", "1800.00", 3, "103", "demo-product-03.png"),
    ("Block Print Kurti", "Breathable cotton kurti with a locally made block print.", "Clothing", "1450.00", 8, "104", "demo-product-04.png"),
    ("Bamboo Basket", "Handmade bamboo storage basket for shelves and desks.", "Home", "750.00", 2, "105", "demo-product-05.png"),
    ("Pearl Earrings", "Lightweight pearl-look earrings with stainless steel hooks.", "Accessories", "450.00", 16, "106", "demo-product-06.png"),
    ("Terracotta Tea Cup Set", "Set of two handmade terracotta tea cups.", "Home", "550.00", 6, "107", "demo-product-07.png"),
    ("Hand-poured Soy Candle", "Small-batch soy candle in a reusable glass jar.", "Home", "500.00", 0, "108", "demo-product-08.png"),
]

DEMO_MESSAGES = [
    ("01712340001", "Apu", "Jute tote bag duita lagbe, Mirpur e pathaben."),
    ("01712340002", "Nadia", "Jamdani Cotton Saree ekta chai, price confirm korben?"),
    ("01712340003", "Rima", "Nakshi Kantha ta ache? ekta nibo."),
    ("01712340004", "Mitu", "Block print kurti 2ta lagbe, size M."),
    ("01712340005", "Sadia", "Bamboo Basket tin ta pathaben please."),
    ("01712340006", "Tania", "Pearl Earrings ek jora nibo, delivery koto?"),
]


class Command(BaseCommand):
    help = "Create or refresh local demo seller, product, and simulator fixtures."

    def handle(self, *args, **options):
        if not settings.DEBUG and not settings.ALLOW_DEMO_SEED:
            raise CommandError("seed_demo requires DEBUG=True or ALLOW_DEMO_SEED=True.")
        username = settings.DEMO_SELLER_USERNAME.strip()
        if not username:
            raise CommandError("DEMO_SELLER_USERNAME must not be empty.")

        user_model = get_user_model()
        seller, _ = user_model.objects.get_or_create(
            username=username,
            defaults={
                "email": "demo-seller@example.test",
                "first_name": "Demo",
                "last_name": "Seller",
                "is_active": True,
            },
        )
        seller.is_active = True
        seller.set_password(DEMO_PASSWORD)
        seller.save(update_fields=["is_active", "password"])

        profile, _ = AccountProfile.objects.get_or_create(
            user=seller,
            defaults={
                "role": AccountProfile.SELLER,
                "phone": "01700000000",
                "store_name": "Demo Dhaka Shop",
            },
        )
        profile.role = AccountProfile.SELLER
        profile.phone = "01700000000"
        profile.store_name = "Demo Dhaka Shop"
        profile.save(update_fields=["role", "phone", "store_name", "email_normalized"])

        asset_directory = settings.BASE_DIR / "demo_assets"
        for name, description, category, price, stock, live_code, image_filename in DEMO_PRODUCTS:
            image_name = f"products/demo/{image_filename}"
            if not default_storage.exists(image_name):
                source_path = asset_directory / image_filename
                if not source_path.is_file():
                    raise CommandError(f"Required demo image is missing: {source_path.name}")
                with source_path.open("rb") as source:
                    image_name = default_storage.save(image_name, File(source))
            Product.objects.update_or_create(
                seller=seller,
                name=name,
                defaults={
                    "description": description,
                    "category": category,
                    "price": Decimal(price),
                    "stock": stock,
                    "live_code": live_code,
                    "image": image_name,
                    "is_active": True,
                },
            )

        for phone, sender_name, text in DEMO_MESSAGES:
            InboundMessage.objects.get_or_create(
                seller=seller,
                channel=InboundMessage.SIMULATOR,
                sender_phone=phone,
                defaults={"sender_name": sender_name, "text": text},
            )

        self.stdout.write(self.style.SUCCESS("Demo seller and fixtures are ready."))
        self.stdout.write(f"Username: {username}")
        self.stdout.write(f"Password: {DEMO_PASSWORD} (fake credential; synthetic demo only)")
