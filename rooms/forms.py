from datetime import timedelta

from django import forms
from django.utils import timezone

from .models import Pact, Room


class RoomForm(forms.ModelForm):
    emoji = forms.ChoiceField(choices=[(e, e) for e in "🔥🧠📚🚀🦁☕👑🎯"])

    class Meta:
        model = Room
        fields = ["name", "emoji"]
        widgets = {"name": forms.TextInput(attrs={"placeholder": "No Supps 2027"})}


class PactForm(forms.ModelForm):
    stake = forms.IntegerField(min_value=1, max_value=100000)
    min_minutes = forms.IntegerField(min_value=10, max_value=600, initial=30, label="Minimum minutes a day")
    days = forms.IntegerField(min_value=2, max_value=120, initial=30, label="How many days?")

    class Meta:
        model = Pact
        fields = ["stake", "min_minutes", "start"]
        widgets = {"start": forms.DateInput(attrs={"type": "date"})}

    def clean_start(self):
        s = self.cleaned_data["start"]
        if s <= timezone.localdate():
            raise forms.ValidationError("Bets start tomorrow at the earliest, so everyone has time to join.")
        return s

    def save(self, commit=True):
        self.instance.end = self.cleaned_data["start"] + timedelta(days=self.cleaned_data["days"] - 1)
        return super().save(commit)
