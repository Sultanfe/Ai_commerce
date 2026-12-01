import json
import re

from .client import AIInvalidOutput, generate_text, register_mock_handler, use_mock_handler


_HASHTAG_PATTERN = re.compile(r"(?<!\w)#[A-Za-z0-9_\u0980-\u09ff]+")
_DEFAULT_HASHTAGS = ["#MadeInBangladesh", "#ShopLocal", "#Bangladesh"]


def _mock_facebook_post(system, user):
    product = json.loads(user)
    language, tone = system.split("|", maxsplit=1)
    english_introductions = {
        "friendly": "A little something special for you!",
        "professional": "Discover this carefully selected product.",
        "festive": "Add a festive touch to your day!",
    }
    bangla_introductions = {
        "friendly": "আপনার জন্য সুন্দর একটি পণ্য!",
        "professional": "যত্নসহকারে তৈরি একটি পণ্য।",
        "festive": "উৎসবের আনন্দে যোগ হোক নতুন রং!",
    }
    english_intro = english_introductions.get(tone, english_introductions["friendly"])
    bangla_intro = bangla_introductions.get(tone, bangla_introductions["friendly"])
    english = (
        f"{english_intro}\n{product['name']}\n{product['description']}\n"
        f"Price: ৳{product['price']} | In stock: {product['stock']}."
    )
    bangla = (
        f"{bangla_intro}\n{product['name']}\n{product['description']}\n"
        f"দাম: ৳{product['price']} | স্টকে আছে: {product['stock']}।"
    )
    if language == "bn":
        body = bangla
    elif language == "both":
        body = f"{bangla}\n\n{english}"
    else:
        body = english
    return f"{body}\n\n{' '.join(_DEFAULT_HASHTAGS)}"


register_mock_handler("facebook_post", _mock_facebook_post)


def generate_facebook_post(product, language, tone):
    if language not in {"bn", "en", "both"} or tone not in {"friendly", "professional", "festive"}:
        raise AIInvalidOutput("Choose a supported language and tone.")
    facts = {
        "name": product.name[:160],
        "description": product.description[:4000],
        "category": product.get_category_display(),
        "price": str(product.price),
        "stock": max(0, min(int(product.stock), 1_000_000)),
    }
    system = (
        f"{language}|{tone}\nWrite a Facebook product post in the requested language and tone. "
        "Only use the product facts in the user data. Never invent specifications, discounts, delivery "
        "promises, or availability. Quote the listed price and stock exactly. The result is a draft for "
        "seller review, not a sale or offer. Include between three and five relevant hashtags."
    )
    with use_mock_handler("facebook_post"):
        text = generate_text(system, json.dumps(facts, ensure_ascii=False))
    text = text.strip()[:4800]
    if not text:
        raise AIInvalidOutput("AI returned an empty Facebook post draft.")
    hashtag_matches = list(_HASHTAG_PATTERN.finditer(text))
    if len(hashtag_matches) > 5:
        parts = []
        cursor = 0
        for index, match in enumerate(hashtag_matches):
            parts.append(text[cursor:match.start()])
            if index < 5:
                parts.append(match.group(0))
            cursor = match.end()
        parts.append(text[cursor:])
        text = "".join(parts).strip()
    hashtags = _HASHTAG_PATTERN.findall(text)
    for hashtag in _DEFAULT_HASHTAGS:
        if len(hashtags) >= 3:
            break
        if hashtag.casefold() not in {tag.casefold() for tag in hashtags}:
            text = f"{text} {hashtag}".strip()
            hashtags.append(hashtag)
    return text
