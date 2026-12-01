from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError

from .models import AccountProfile, Complaint, ConversationMessage, Order, Product


class RegistrationForm(UserCreationForm):
    username = forms.CharField(max_length=150)
    email = forms.EmailField()
    phone = forms.CharField(max_length=30)
    store_name = forms.CharField(max_length=120, required=False)
    national_id_number = forms.CharField(max_length=17, required=False, label="National ID card number")

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")

    def clean_username(self):
        username = self.cleaned_data["username"].strip().casefold()
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError("This username is already in use.")
        return username

    def _get_validation_exclusions(self):
        exclude = super()._get_validation_exclusions()
        exclude.add("username")
        return exclude

    def clean_email(self):
        email = self.cleaned_data["email"].strip().casefold()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("An account with this email address already exists.")
        return email

    def clean_national_id_number(self):
        national_id = self.cleaned_data.get("national_id_number", "").strip()
        if not national_id:
            if self.role == AccountProfile.SELLER:
                raise ValidationError("A national ID card number is required for seller accounts.")
            return None
        canonical_number = national_id.replace(" ", "").replace("-", "")
        if not canonical_number.isdigit() or len(canonical_number) not in (10, 13, 17):
            raise ValidationError("Enter a valid 10, 13, or 17 digit Bangladesh NID number.")
        if AccountProfile.objects.filter(national_id_number=canonical_number).exists():
            raise ValidationError("This national ID number is already linked to an account.")
        return canonical_number

    def validate_password_for_user(self, user, password_field_name="password2"):
        password = self.cleaned_data.get(password_field_name)
        if password and len(password) < 8:
            self.add_error(password_field_name, "Your password must contain at least 8 characters.")

    def __init__(self, *args, role, **kwargs):
        super().__init__(*args, **kwargs)
        self.role = role
        self.fields["password1"].help_text = "Your password must contain at least 8 characters."
        self.fields["password2"].help_text = "Enter the same password again."
        if role == "seller":
            self.fields["store_name"].required = True
            self.fields["national_id_number"].help_text = "Enter your 10, 13, or 17 digit Bangladesh NID number."
        else:
            self.fields.pop("store_name")
            self.fields.pop("national_id_number")
        self.fields["username"].help_text = "Choose a unique username."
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
    username = forms.CharField(max_length=150)

    def clean_username(self):
        return self.cleaned_data["username"].strip().casefold()


class ProductForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = ["name", "category", "description", "price", "image", "video"]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 5}),
            "price": forms.NumberInput(attrs={"min": "0.01", "step": "0.01"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-input"


class CheckoutForm(forms.Form):
    recipient_name = forms.CharField(max_length=160)
    phone = forms.CharField(max_length=30)
    delivery_address = forms.CharField(widget=forms.Textarea(attrs={"rows": 4}))
    payment_method = forms.ChoiceField(choices=Order.PAYMENT_METHOD_CHOICES, widget=forms.RadioSelect)
    payment_reference = forms.CharField(max_length=100, required=False)

    def __init__(self, *args, payment_settings, **kwargs):
        super().__init__(*args, **kwargs)
        choices = []
        if payment_settings.bkash_number:
            choices.append((Order.BKASH, "bKash"))
        if payment_settings.rocket_number:
            choices.append((Order.ROCKET, "Rocket"))
        if payment_settings.cash_on_delivery_enabled:
            choices.append((Order.COD, "Cash on delivery (+৳50)"))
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
            self.add_error("payment_reference", "Enter the transaction ID after paying to the marketplace number.")
        return cleaned_data


class MessageForm(forms.ModelForm):
    class Meta:
        model = ConversationMessage
        fields = ["body"]
        widgets = {"body": forms.Textarea(attrs={"rows": 3, "placeholder": "Write a message..."})}


class ComplaintForm(forms.ModelForm):
    class Meta:
        model = Complaint
        fields = ["subject", "details"]
        widgets = {"details": forms.Textarea(attrs={"rows": 5})}
