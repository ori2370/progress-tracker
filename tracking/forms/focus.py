from django import forms

from ..models import TennisFocus


class TennisFocusForm(forms.ModelForm):
    class Meta:
        model = TennisFocus
        fields = [
            "title",
            "goal",
            "start_date",
            "end_date",
            "target_sessions",
        ]
        labels = {
            "title": "What are you working on?",
            "goal": "What do you want to improve?",
            "end_date": "End date (optional)",
            "target_sessions": "Session target (optional)",
        }
        help_texts = {
            "title": (
                "For example: backhand consistency or serve placement."
            ),
            "end_date": "Leave blank for an ongoing focus.",
            "target_sessions": (
                "Leave blank to track sessions without a target."
            ),
        }
        widgets = {
            "goal": forms.Textarea(attrs={"rows": 3}),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "target_sessions": forms.NumberInput(attrs={"min": 1}),
        }