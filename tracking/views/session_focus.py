from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import UpdateView

from ..forms.focus import TennisFocusForm
from ..forms.session_focus import SessionFocusForm
from ..models import TennisSession


class SessionFocusMixin:
    def creating_focus(self):
        return self.request.POST.get("new_focus") == "1"

    def get_new_focus_form(self):
        if not hasattr(self, "_new_focus_form"):
            self._new_focus_form = TennisFocusForm(
                data=(
                    self.request.POST
                    if self.request.method == "POST"
                    and self.creating_focus()
                    else None
                ),
                prefix="new-focus",
                initial={"start_date": timezone.localdate()},
            )

        return self._new_focus_form

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["new_focus_form"] = self.get_new_focus_form()
        context["creating_focus"] = self.creating_focus()
        return context

    def validate_focus_choice(self, form):
        if not self.creating_focus():
            return True

        focus_valid = self.get_new_focus_form().is_valid()

        if form.cleaned_data.get("training_focus"):
            form.add_error(
                "training_focus",
                "Choose an existing focus or create a new one, not both.",
            )
            return False

        return focus_valid

    def save_focus_choice(self, form):
        if self.creating_focus():
            focus = self.get_new_focus_form().save(commit=False)
            focus.user = self.request.user
            focus.save()
            return focus

        return form.cleaned_data.get("training_focus")


class SessionFocusUpdateView(
    LoginRequiredMixin,
    SessionFocusMixin,
    UpdateView,
):
    model = TennisSession
    form_class = SessionFocusForm
    template_name = "tracking/session_focus_form.html"
    success_url = reverse_lazy("tracking:tennis-list")
    login_url = "/account/login/"

    def get_queryset(self):
        return super().get_queryset().filter(user=self.request.user)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        if not self.validate_focus_choice(form):
            return self.form_invalid(form)

        with transaction.atomic():
            session = get_object_or_404(
                self.get_queryset().select_for_update(),
                pk=self.object.pk,
            )
            session.training_focus = self.save_focus_choice(form)
            session.save(update_fields=["training_focus"])
            self.object = session

        from django.http import HttpResponseRedirect

        return HttpResponseRedirect(self.get_success_url())