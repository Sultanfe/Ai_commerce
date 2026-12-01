from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from .models import AccountProfile


def marketplace_role_required(role):
    def decorator(view):
        @login_required
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            profile = AccountProfile.objects.filter(user=request.user).first()
            if profile is None or profile.role != role:
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapped

    return decorator


buyer_required = marketplace_role_required(AccountProfile.BUYER)
seller_required = marketplace_role_required(AccountProfile.SELLER)
