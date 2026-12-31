from django import forms

from .models import ContactMessage


class ContactForm(forms.ModelForm):
    # Hidden from people; bots that fill in every field give themselves away.
    website = forms.CharField(
        required=False,
        label="Leave this field empty",
        widget=forms.TextInput(attrs={"tabindex": "-1", "autocomplete": "off"}),
    )

    class Meta:
        model = ContactMessage
        fields = ["name", "email", "subject", "message"]
        widgets = {
            "name": forms.TextInput(attrs={"autocomplete": "name"}),
            "email": forms.EmailInput(attrs={"autocomplete": "email"}),
            "message": forms.Textarea(attrs={"rows": 5}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, auto_id="contact_%s", **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"

    def clean_subject(self):
        # The subject ends up in an email header, which cannot hold line breaks.
        return " ".join(self.cleaned_data["subject"].split())

    @property
    def is_spam(self):
        return bool(self.cleaned_data.get("website"))
