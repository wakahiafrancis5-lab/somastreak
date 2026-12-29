import re

from django import forms

from .models import COLORS, User, clean_reg


class JoinForm(forms.Form):
    name = forms.CharField(max_length=60, min_length=2, label="Your name",
                           widget=forms.TextInput(attrs={"placeholder": "First and last name", "autocomplete": "name"}))
    reg = forms.CharField(max_length=40, min_length=3, label="Registration number",
                          widget=forms.TextInput(attrs={"placeholder": "As it is on your student ID", "autocapitalize": "characters",
                                                        "autocomplete": "username"}))
    pin = forms.CharField(required=False, max_length=6, label="PIN (only if you set one)",
                          widget=forms.PasswordInput(attrs={"inputmode": "numeric", "placeholder": "••••",
                                                            "autocomplete": "current-password"}))

    password = forms.CharField(required=False, max_length=128, strip=False, label="Password",
                               widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))

    def clean_name(self):
        return " ".join(self.cleaned_data["name"].split())

    def clean_reg(self):
        reg = clean_reg(self.cleaned_data["reg"])
        if not re.fullmatch(r"[A-Z0-9/.\-_]+", reg):
            raise forms.ValidationError("Use letters, numbers, / and - only.")
        return reg


class GoalMixin(forms.Form):
    hours = forms.IntegerField(min_value=0, max_value=16, label="Hours")
    minutes = forms.IntegerField(min_value=0, max_value=59, label="Minutes")

    def clean(self):
        d = super().clean()
        total = (d.get("hours") or 0) * 60 + (d.get("minutes") or 0)
        if not self.errors and not 10 <= total <= 960:
            raise forms.ValidationError("Pick a goal between 10 minutes and 16 hours. Even you need sleep.")
        d["goal"] = total
        return d


class WelcomeForm(GoalMixin):
    pass


class ProfileForm(GoalMixin):
    name = forms.CharField(max_length=60, min_length=2)
    color = forms.ChoiceField(choices=[(c, c) for c in COLORS])

    def clean_name(self):
        return " ".join(self.cleaned_data["name"].split())


class PinForm(forms.Form):
    current = forms.CharField(required=False, max_length=6)
    new = forms.RegexField(r"^\d{4,6}$", error_messages={"invalid": "A PIN is 4 to 6 digits."})

    def __init__(self, user, *a, **k):
        self.user: User = user
        super().__init__(*a, **k)

    def clean_current(self):
        v = self.cleaned_data["current"]
        if self.user.pin and not self.user.check_pin(v):
            raise forms.ValidationError("That is not your current PIN.")
        return v
