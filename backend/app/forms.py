"""Server-side validation. Every rule here is also hinted client-side, but never trusted from the browser."""
import re

from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.utils import timezone

from . import services
from .models import (
    Building,
    Department,
    EquipmentConditionLog,
    MaintenanceRequest,
    Reservation,
    Resource,
    ResourceCategory,
    User,
)

DATETIME_LOCAL = "%Y-%m-%dT%H:%M"
ID_PATTERN = re.compile(r"^[A-Za-z0-9-]{4,30}$")


def style_widgets(form):
    """Apply Bootstrap 5 classes to every widget."""
    for field in form.fields.values():
        widget = field.widget
        if isinstance(widget, forms.CheckboxInput):
            widget.attrs["class"] = "form-check-input"
        elif isinstance(widget, (forms.Select, forms.SelectMultiple)):
            widget.attrs["class"] = "form-select"
        else:
            widget.attrs["class"] = "form-control"


class LoginForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_widgets(self)
        self.fields["username"].widget.attrs.pop("autofocus", None)
        self.fields["username"].widget.attrs.update({
            "autocomplete": "username",
            "placeholder": "Enter your username",
        })
        self.fields["password"].widget.attrs.update({
            "autocomplete": "current-password",
            "placeholder": "Enter your password",
        })
        self.error_messages["invalid_login"] = "That username and password do not match. Check both and try again."


class RegisterForm(UserCreationForm):
    role = forms.ChoiceField(
        choices=[(User.Role.STUDENT, "Student"), (User.Role.FACULTY, "Faculty")],
        help_text="Facility admins and custodians are created by an administrator.",
    )
    department = forms.ModelChoiceField(queryset=Department.objects.all(), required=False, empty_label="Select a department")

    class Meta:
        model = User
        fields = ("first_name", "last_name", "username", "email", "role", "department", "id_number")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("first_name", "last_name", "email"):
            self.fields[name].required = True
        self.fields["id_number"].required = True
        self.fields["id_number"].help_text = "Letters, numbers and hyphens, 4 to 30 characters."
        style_widgets(self)
        self.fields["email"].widget.attrs["autocomplete"] = "email"
        self.fields["password1"].widget.attrs["autocomplete"] = "new-password"
        self.fields["password2"].widget.attrs["autocomplete"] = "new-password"

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def clean_id_number(self):
        value = self.cleaned_data["id_number"].strip()
        if not ID_PATTERN.match(value):
            raise forms.ValidationError("Use 4 to 30 letters, numbers or hyphens.")
        if User.objects.filter(id_number__iexact=value).exists():
            raise forms.ValidationError("This ID number is already registered.")
        return value

    def clean_role(self):
        role = self.cleaned_data["role"]
        if role not in User.REQUESTER_ROLES:       # defence against a tampered POST
            raise forms.ValidationError("Choose Student or Faculty.")
        return role


class ReservationForm(forms.Form):
    resource = forms.ModelChoiceField(queryset=Resource.objects.select_related("category", "building"))
    start_time = forms.DateTimeField(input_formats=[DATETIME_LOCAL, "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"])
    end_time = forms.DateTimeField(input_formats=[DATETIME_LOCAL, "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"])
    purpose = forms.CharField(min_length=5, max_length=255)
    attendees = forms.IntegerField(min_value=1, max_value=1000, initial=1)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_widgets(self)

    def clean_purpose(self):
        return " ".join(self.cleaned_data["purpose"].split())

    def clean(self):
        cleaned = super().clean()
        resource, start, end = cleaned.get("resource"), cleaned.get("start_time"), cleaned.get("end_time")
        if resource and start and end:
            errors = services.rule_errors(resource, start, end, cleaned.get("attendees") or 1)
            if errors:
                raise forms.ValidationError(errors)
        return cleaned


class ReviewForm(forms.Form):
    action = forms.ChoiceField(choices=[("approve", "approve"), ("reject", "reject")])
    remarks = forms.CharField(required=False, max_length=255)


class ResourceForm(forms.ModelForm):
    class Meta:
        model = Resource
        fields = ("name", "category", "building", "location_detail", "capacity", "asset_tag", "description", "status")
        widgets = {"description": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_widgets(self)

    def clean_asset_tag(self):
        return (self.cleaned_data.get("asset_tag") or "").strip() or None  # keep NULL so UNIQUE allows many blanks

    def clean_name(self):
        return " ".join(self.cleaned_data["name"].split())


class ConditionLogForm(forms.Form):
    resource = forms.ModelChoiceField(queryset=Resource.objects.select_related("category", "building"))
    reservation = forms.ModelChoiceField(
        queryset=Reservation.objects.none(), required=False, empty_label="Not linked to a reservation",
    )
    condition = forms.ChoiceField(choices=EquipmentConditionLog.Condition.choices)
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 4}), max_length=2000)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # built per request so 'now' is never stale
        self.fields["reservation"].queryset = Reservation.objects.filter(
            status=Reservation.Status.APPROVED, end_time__lte=timezone.now()
        ).select_related("resource", "requester")
        style_widgets(self)

    def clean(self):
        cleaned = super().clean()
        resource, reservation = cleaned.get("resource"), cleaned.get("reservation")
        if resource and reservation and reservation.resource_id != resource.pk:
            self.add_error("reservation", "That reservation is for a different resource.")
        condition = cleaned.get("condition")
        if condition in EquipmentConditionLog.NEEDS_ATTENTION and len((cleaned.get("notes") or "").strip()) < 5:
            self.add_error("notes", "Describe the damage so the repair team knows what to fix.")
        return cleaned


class MaintenanceRequestForm(forms.ModelForm):
    class Meta:
        model = MaintenanceRequest
        fields = ("resource", "title", "description", "priority")
        widgets = {"description": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["resource"].queryset = Resource.objects.exclude(status=Resource.Status.RETIRED).select_related("building")
        self.fields["title"].min_length = 5
        style_widgets(self)

    def clean_title(self):
        title = " ".join(self.cleaned_data["title"].split())
        if len(title) < 5:
            raise forms.ValidationError("Use at least 5 characters so the issue is clear.")
        return title

    def clean_description(self):
        text = self.cleaned_data["description"].strip()
        if len(text) < 10:
            raise forms.ValidationError("Describe the problem in at least 10 characters.")
        return text
