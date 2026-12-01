from django import forms
from django.core.exceptions import ValidationError as DjangoValidationError
from django.forms import BaseFormSet, formset_factory
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from .ai.order_extraction import normalize_bd_phone
from .models import (
    AccountProfile,
    Complaint,
    ConversationMessage,
    GeneratedPost,
    InboundMessage,
    Order,
    Product,
)


class RegistrationForm(UserCreationForm):
    username = forms.CharField(max_length=150, label=_("Username"))
    email = forms.EmailField(label=_("Email address"))
    phone = forms.CharField(max_length=30, label=_("Phone"))
    store_name = forms.CharField(max_length=120, required=False, label=_("Store name"))
    national_id_number = forms.CharField(max_length=17, required=False, label=_("National ID card number"))

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")

    def clean_username(self):
        username = self.cleaned_data["username"].strip().casefold()
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError(_("This username is already in use."))
        return username

    def _get_validation_exclusions(self):
        exclude = super()._get_validation_exclusions()
        exclude.add("username")
        return exclude

    def clean_email(self):
        email = self.cleaned_data["email"].strip().casefold()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError(_("An account with this email address already exists."))
        return email

    def clean_national_id_number(self):
        national_id = self.cleaned_data.get("national_id_number", "").strip()
        if not national_id:
            if self.role == AccountProfile.SELLER:
                raise ValidationError(_("A national ID card number is required for seller accounts."))
            return None
        canonical_number = national_id.replace(" ", "").replace("-", "")
        if not canonical_number.isdigit() or len(canonical_number) not in (10, 13, 17):
            raise ValidationError(_("Enter a valid 10, 13, or 17 digit Bangladesh NID number."))
        if AccountProfile.objects.filter(national_id_number=canonical_number).exists():
            raise ValidationError(_("This national ID number is already linked to an account."))
        return canonical_number

    def validate_password_for_user(self, user, password_field_name="password2"):
        password = self.cleaned_data.get(password_field_name)
        if password and len(password) < 8:
            self.add_error(password_field_name, _("Your password must contain at least 8 characters."))

    def __init__(self, *args, role, **kwargs):
        super().__init__(*args, **kwargs)
        self.role = role
        self.fields["national_id_number"].widget = forms.PasswordInput(render_value=False)
        self.fields["password1"].help_text = _("Your password must contain at least 8 characters.")
        self.fields["password2"].help_text = _("Enter the same password again.")
        if role == "seller":
            self.fields["store_name"].required = True
            self.fields["national_id_number"].help_text = _("Enter your 10, 13, or 17 digit Bangladesh NID number.")
        else:
            self.fields.pop("store_name")
            self.fields.pop("national_id_number")
        self.fields["username"].help_text = _("Choose a unique username.")
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-input"

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            from .models import AccountProfile

            AccountProfile.objects.create(
                user=user,
                role=self.role,
                phone=self.cleaned_data["phone"],
                store_name=self.cleaned_data.get("store_name", ""),
                national_id_number=self.cleaned_data.get("national_id_number"),
            )
        return user


class MarketplaceAuthenticationForm(AuthenticationForm):
    username = forms.CharField(max_length=150, label=_("Username"))

    def clean_username(self):
        return self.cleaned_data["username"].strip().casefold()


class ProductForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = ["name", "category", "description", "price", "stock", "image", "video"]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 5}),
            "price": forms.NumberInput(attrs={"min": "0.01", "step": "0.01"}),
            "stock": forms.NumberInput(attrs={"min": "0", "step": "1"}),
        }
        labels = {
            "name": _("Product name"),
            "category": _("Category"),
            "description": _("Description"),
            "price": _("Price"),
            "stock": _("Stock"),
            "image": _("Product image"),
            "video": _("Product video"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["stock"].required = False
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-input"


class SellerShippingForm(forms.Form):
    courier_name = forms.CharField(max_length=100, label=_("Courier name"))
    tracking_id = forms.CharField(max_length=100, label=_("Tracking ID"))

    def clean_courier_name(self):
        return self.cleaned_data["courier_name"].strip()

    def clean_tracking_id(self):
        return self.cleaned_data["tracking_id"].strip()


class CheckoutForm(forms.Form):
    recipient_name = forms.CharField(max_length=160, label=_("Recipient name"))
    phone = forms.CharField(max_length=30, label=_("Phone"))
    delivery_address = forms.CharField(label=_("Delivery address"), widget=forms.Textarea(attrs={"rows": 4}))
    payment_method = forms.ChoiceField(label=_("Payment method"), choices=Order.PAYMENT_METHOD_CHOICES, widget=forms.RadioSelect)
    payment_reference = forms.CharField(max_length=100, required=False, label=_("Transaction ID"))

    def __init__(self, *args, payment_settings, **kwargs):
        super().__init__(*args, **kwargs)
        choices = []
        if payment_settings.bkash_number:
            choices.append((Order.BKASH, "bKash"))
        if payment_settings.rocket_number:
            choices.append((Order.ROCKET, "Rocket"))
        if payment_settings.cash_on_delivery_enabled:
            choices.append((Order.COD, _("Cash on delivery (+৳50)")))
        self.fields["payment_method"].choices = choices
        if not choices:
            self.fields["payment_method"].disabled = True
        for name, field in self.fields.items():
            if name != "payment_method":
                field.widget.attrs["class"] = "form-input"

    def clean(self):
        cleaned_data = super().clean()
        method = cleaned_data.get("payment_method")
        if method in (Order.BKASH, Order.ROCKET) and not cleaned_data.get("payment_reference", "").strip():
            self.add_error("payment_reference", _("Enter the transaction ID after paying to the marketplace number."))
        return cleaned_data


class MessageForm(forms.ModelForm):
    class Meta:
        model = ConversationMessage
        fields = ["body"]
        labels = {"body": _("Your message")}
        widgets = {"body": forms.Textarea(attrs={"rows": 3, "placeholder": _("Write a message...")})}


class ComplaintForm(forms.ModelForm):
    class Meta:
        model = Complaint
        fields = ["subject", "details"]
        labels = {"subject": _("Subject"), "details": _("Details")}
        widgets = {"details": forms.Textarea(attrs={"rows": 5})}


class ChatOrderInputForm(forms.Form):
    source = forms.ChoiceField(label=_("Order source"), choices=[
        (Order.SOURCE_MANUAL, _("Manual")),
        (Order.SOURCE_WHATSAPP, _("WhatsApp")),
        (Order.SOURCE_FACEBOOK, _("Facebook")),
    ])
    message = forms.CharField(label=_("Customer message"), max_length=4000, widget=forms.Textarea(attrs={"rows": 6}))
    inbound_message_id = forms.IntegerField(required=False, widget=forms.HiddenInput)


class ChatOrderReviewForm(forms.Form):
    inbound_message_id = forms.IntegerField(required=False, widget=forms.HiddenInput)
    customer_name = forms.CharField(max_length=160, label=_("Customer name"))
    phone = forms.CharField(max_length=30, label=_("Phone"))
    delivery_address = forms.CharField(
        max_length=5000,
        label=_("Delivery address"),
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    source = forms.ChoiceField(label=_("Order source"), choices=ChatOrderInputForm.base_fields["source"].choices)
    unmatched_text = forms.CharField(
        required=False,
        max_length=2000,
        label=_("Unmatched text"),
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    notes = forms.CharField(
        required=False,
        max_length=2000,
        label=_("Notes"),
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def clean_phone(self):
        phone = normalize_bd_phone(self.cleaned_data["phone"])
        if not phone:
            raise DjangoValidationError(_("Enter a valid Bangladesh mobile number."))
        return phone


class ChatOrderItemForm(forms.Form):
    product = forms.ModelChoiceField(
        queryset=Product.objects.none(),
        required=False,
        empty_label=_("Choose a product"),
        label=_("Product"),
    )
    quantity = forms.IntegerField(
        min_value=1,
        max_value=20,
        initial=1,
        label=_("Quantity"),
        widget=forms.NumberInput(attrs={"min": "1", "max": "20"}),
    )
    DELETE = forms.BooleanField(required=False)

    def __init__(self, *args, seller, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.filter(seller=seller, is_active=True)
        self.fields["product"].label_from_instance = lambda product: (
            f"{product.name} - ৳{product.price} ({product.stock} in stock)"
        )

    def clean(self):
        cleaned_data = super().clean()
        product = cleaned_data.get("product")
        quantity = cleaned_data.get("quantity")
        if product and quantity:
            if product.stock < 1:
                self.add_error("product", _("This product is out of stock."))
            elif quantity > product.stock:
                self.add_error("quantity", _("Only %(stock)s unit(s) are in stock.") % {"stock": product.stock})
        return cleaned_data


class BaseChatOrderItemFormSet(BaseFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        if not any(
            form.cleaned_data.get("product") and not form.cleaned_data.get("DELETE")
            for form in self.forms
        ):
            raise DjangoValidationError(_("Add at least one in-stock product."))


ChatOrderItemFormSet = formset_factory(
    ChatOrderItemForm,
    formset=BaseChatOrderItemFormSet,
    extra=1,
    can_delete=True,
)


class PostOptionsForm(forms.Form):
    language = forms.ChoiceField(label=_("Language"), choices=GeneratedPost.LANGUAGE_CHOICES)
    tone = forms.ChoiceField(label=_("Tone"), choices=[
        ("friendly", _("Friendly")),
        ("professional", _("Professional")),
        ("festive", _("Festive")),
    ])


class GeneratedPostSaveForm(forms.Form):
    text = forms.CharField(label=_("Post text"), max_length=5000, widget=forms.Textarea(attrs={"rows": 8}))
    language = forms.ChoiceField(label=_("Language"), choices=GeneratedPost.LANGUAGE_CHOICES)


class SimulatorMessageForm(forms.Form):
    channel = forms.ChoiceField(label=_("Simulated channel"), choices=InboundMessage.CHANNEL_CHOICES)
    sender_name = forms.CharField(max_length=160, label=_("Sender name"))
    sender_phone = forms.CharField(max_length=30, required=False, label=_("Sender phone"))
    text = forms.CharField(
        max_length=4000,
        label=_("Customer message"),
        widget=forms.Textarea(attrs={"rows": 5}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-input"


class InboundReplyForm(forms.Form):
    reply_text = forms.CharField(
        max_length=4000,
        label=_("Your reply"),
        widget=forms.Textarea(attrs={"rows": 3}),
    )
