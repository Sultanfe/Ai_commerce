from .models import AccountProfile


def marketplace_context(request):
    account_role = None
    if request.user.is_authenticated:
        account_role = AccountProfile.objects.filter(user=request.user).values_list("role", flat=True).first()
    cart = request.session.get("marketplace_cart", {})
    try:
        cart_count = sum(max(0, int(quantity)) for quantity in cart.values())
    except (AttributeError, TypeError, ValueError):
        cart_count = 0
    return {"account_role": account_role, "cart_count": cart_count}
