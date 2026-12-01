from django.urls import path
from . import views

urlpatterns = [
    path("", views.index, name="home"),
    path("product/<int:product_id>/", views.product_detail, name="product_detail"),
    path("register/buyer/", views.register, {"role": "buyer"}, name="register_buyer"),
    path("register/seller/", views.register, {"role": "seller"}, name="register_seller"),
    path("login/", views.sign_in, name="login"),
    path("logout/", views.sign_out, name="logout"),
    path("cart/", views.cart_view, name="cart"),
    path("cart/add/<int:product_id>/", views.cart_add, name="cart_add"),
    path("cart/update/<int:product_id>/", views.cart_update, name="cart_update"),
    path("checkout/", views.checkout, name="checkout"),
    path("orders/", views.orders, name="orders"),
    path("orders/<int:order_id>/", views.order_detail, name="order_detail"),
    path("orders/<int:order_id>/complaint/", views.create_complaint, name="create_complaint"),
    path("seller/", views.seller_dashboard, name="seller_dashboard"),
    path("seller/products/add/", views.product_create, name="product_create"),
    path("seller/products/<int:product_id>/edit/", views.product_edit, name="product_edit"),
    path("seller/products/<int:product_id>/archive/", views.product_archive, name="product_archive"),
    path("messages/", views.inbox, name="inbox"),
    path("messages/start/<int:product_id>/", views.start_conversation, name="start_conversation"),
    path("messages/<int:conversation_id>/", views.conversation_detail, name="conversation_detail"),
]