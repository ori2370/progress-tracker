from django import forms

from ..models import TennisFocus, TennisSession


class SessionFocusForm(forms.ModelForm):
    class Meta:
        model = TennisSession
        fields = ["training_focus"]
        labels = {
            "training_focus": "Training focus",
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["training_focus"].queryset = (
            TennisFocus.objects.filter(user=user)
        )
        self.fields["training_focus"].empty_label = "No training focus"