from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404
from django.views.generic import TemplateView

from ..models import ExerciseDefinition
from ..services.training_progress import get_training_progress


class TrainingProgressView(LoginRequiredMixin, TemplateView):
    template_name = "tracking/training_progress.html"
    login_url = "/account/login/"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        definition = None
        definition_id = self.request.GET.get("exercise", "")

        if definition_id:
            definition = get_object_or_404(
                ExerciseDefinition,
                pk=definition_id if definition_id.isdigit() else 0,
                user=self.request.user,
            )

        context.update(
            get_training_progress(
                self.request.user,
                period=self.request.GET.get("period", "90"),
                definition=definition,
            )
        )

        return context