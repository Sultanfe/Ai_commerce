import re
import unicodedata

from .ai.order_extraction import normalize_bd_phone
from .models import Product


_BANGLA_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_PHONE_PATTERN = re.compile(r"(?<!\d)(?:\+?88|00880)?0?1[3-9][0-9০-৯]{8}(?!\d)")
_QUANTITY_PATTERN = re.compile(
    r"^(?:x\s*(?P<before>\d+)|(?P<after>\d+)\s*x)(?:\s+|$)",
    re.IGNORECASE,
)


def parse_live_comment_lines(text, seller):
    products = {
        product.live_code.casefold(): product
        for product in Product.objects.filter(
            seller=seller,
            is_active=True,
        ).exclude(live_code="")
    }
    drafts = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(maxsplit=1)
        code = parts[0].strip(".,:;#").upper()[:24]
        remainder = parts[1] if len(parts) > 1 else ""
        quantity = 1
        normalized_remainder = unicodedata.normalize("NFKC", remainder.translate(_BANGLA_DIGITS))
        quantity_match = _QUANTITY_PATTERN.match(normalized_remainder)
        if quantity_match:
            quantity = int(quantity_match.group("before") or quantity_match.group("after"))
            normalized_remainder = normalized_remainder[quantity_match.end():]

        phone_match = _PHONE_PATTERN.search(normalized_remainder)
        phone = normalize_bd_phone(phone_match.group()) if phone_match else ""
        if phone_match:
            before_phone = normalized_remainder[:phone_match.start()].strip()
            after_phone = normalized_remainder[phone_match.end():].strip()
            customer_name = before_phone
            delivery_address = after_phone
            if not customer_name and delivery_address:
                address_parts = delivery_address.split(maxsplit=1)
                customer_name = address_parts[0]
                delivery_address = address_parts[1] if len(address_parts) > 1 else ""
        else:
            remaining_parts = normalized_remainder.split(maxsplit=1)
            customer_name = remaining_parts[0] if remaining_parts else ""
            delivery_address = remaining_parts[1] if len(remaining_parts) > 1 else ""

        drafts.append({
            "live_code": code,
            "product": products.get(code.casefold()),
            "quantity": quantity,
            "recipient_name": customer_name[:160],
            "phone": phone,
            "delivery_address": delivery_address[:5000],
        })
    return drafts
