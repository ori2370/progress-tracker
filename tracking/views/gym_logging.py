from django.db import transaction
from django.db.models import Max
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.generic import CreateView, DeleteView, UpdateView
from .weight_basis import LegacyExerciseWeightBasisView
from ..forms.gym import GymSetForm
from .gym import OwnedGymDataMixin
from ..models import GymExercise, GymSet,ExerciseTrackingMode,GymWorkout
from django.http import HttpResponseRedirect
from ..services.weight_progression import should_suggest_weight_progression

class ExerciseProgressMixin:
    def get_progress_context(self, exercise):
        definition = exercise.definition

        if definition is None:
            return {}

        today = timezone.localdate()

        # Compare against workouts dated no later than this workout.
        cutoff = min(today, exercise.workout.date)

        previous = (
            GymExercise.objects.filter(
                definition=definition,
                workout__user=self.request.user,
                workout__date__lte=cutoff,
                sets__isnull=False,
                tracking_mode=exercise.tracking_mode,
            )
            .exclude(workout_id=exercise.workout_id)
            .select_related("workout")
            .prefetch_related("sets")
            .distinct()
            .order_by(
                "-workout__date",
                "-workout__start_time",
                "-workout__created_at",
                "-pk",
            )
            .first()
        )

        eligible_sets = GymSet.objects.filter(
            set_type=GymSet.SetType.WORKING,
            exercise__definition=definition,
            exercise__workout__user=self.request.user,
            exercise__workout__date__lte=today,
            exercise__tracking_mode=exercise.tracking_mode,
        ).select_related("exercise__workout")

        if exercise.tracking_mode == ExerciseTrackingMode.DURATION:
            personal_best = (
                eligible_sets.filter(duration_seconds__isnull=False)
                .order_by(
                    "-duration_seconds",
                    "-exercise__workout__date",
                    "-pk",
                )
                .first()
            )
        else:
            best_by_basis = {}

            ranked_sets = eligible_sets.filter(
                reps__isnull=False,
                weight_kg__isnull=False,
                duration_seconds__isnull=True,
            ).order_by(
                "-weight_kg",
                "-reps",
                "-exercise__workout__date",
                "-pk",
            )

            for entry in ranked_sets:
                best_by_basis.setdefault(entry.weight_basis, entry)

            strength_bests = list(best_by_basis.values())

            personal_best = (
                strength_bests[0]
                if len(strength_bests) == 1
                else None
            )
        multiple_weight_bests = (
            strength_bests
            if (
                exercise.tracking_mode == ExerciseTrackingMode.STRENGTH
                and len(strength_bests) > 1
            )
            else []
        )
        return {
            "exercise_definition": definition,
            "suggest_weight_progression": should_suggest_weight_progression(
                exercise
            ),
            "previous_performance": previous,
            "personal_best": personal_best,
            "multiple_weight_bests": multiple_weight_bests,
        }


class GymSetCreateView(
    OwnedGymDataMixin,
    ExerciseProgressMixin,
    CreateView,
):
    model = GymSet
    form_class = GymSetForm
    template_name = "tracking/gym_set_form.html"

    def get_queryset(self):
        return GymSet.objects.filter(
            exercise__workout__user=self.request.user
        )

    def get_exercise(self):
        if not hasattr(self, "_exercise"):
            self._exercise = get_object_or_404(
                GymExercise.objects.select_related(
                    "workout",
                    "definition",
                ),
                pk=self.kwargs["exercise_pk"],
                workout__user=self.request.user,
            )

        return self._exercise
    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["exercise"] = self.get_exercise()
        return kwargs
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        exercise = self.get_exercise()

        context["exercise"] = exercise
        context["recorded_sets"] = exercise.sets.all()
        context.update(self.get_progress_context(exercise))

        return context

    def form_valid(self, form):
        exercise = self.get_exercise()

        with transaction.atomic():
            GymExercise.objects.select_for_update().get(pk=exercise.pk)

            last_number = exercise.sets.aggregate(
                last=Max("number")
            )["last"]

            form.instance.exercise = exercise
            form.instance.number = (last_number or 0) + 1

            return super().form_valid(form)

    def get_success_url(self):
        return reverse(
            "tracking:gym-set-create",
            kwargs={"exercise_pk": self.get_exercise().pk},
        )


class GymSetUpdateView(
    OwnedGymDataMixin,
    ExerciseProgressMixin,
    UpdateView,
):
    model = GymSet
    form_class = GymSetForm
    template_name = "tracking/gym_set_form.html"

    def get_queryset(self):
        return GymSet.objects.filter(
            exercise__workout__user=self.request.user
        ).select_related(
            "exercise__workout",
            "exercise__definition",
        )

    def post(self, request, *args, **kwargs):
        if request.POST.get("action") == "apply_basis":
            entry = self.get_object()

            return LegacyExerciseWeightBasisView.as_view()(
                request,
                exercise_pk=entry.exercise_id,
            )

        return super().post(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["exercise"] = self.object.exercise
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        exercise = self.object.exercise
        recorded = list(exercise.sets.all())

        context["exercise"] = exercise
        context["recorded_sets"] = recorded
        context["can_set_legacy_weight_basis"] = (
            not exercise.workout.is_in_progress
            and bool(recorded)
            and all(
                entry.weight_basis == ""
                and entry.weight_kg is not None
                and entry.reps is not None
                and entry.duration_seconds is None
                for entry in recorded
            )
        )
        context.update(self.get_progress_context(exercise))

        return context

    def get_success_url(self):
        return reverse(
            "tracking:gym-sets-log",
            kwargs={"exercise_pk": self.object.exercise_id},
        )

class GymSetDeleteView(OwnedGymDataMixin, DeleteView):
    model = GymSet
    template_name = "tracking/gym_set_confirm_delete.html"

    def get_queryset(self):
        return GymSet.objects.filter(
            exercise__workout__user=self.request.user,
        ).select_related(
            "exercise__workout",
        )

    def get_success_url(self):
        return reverse(
            "tracking:gym-sets-log",
            kwargs={"exercise_pk": self.object.exercise_id},
        )

    def form_valid(self, form):
        redirect_url = self.get_success_url()
        exercise_id = self.object.exercise_id
        workout_id = self.object.exercise.workout_id

        with transaction.atomic():
            get_object_or_404(
                GymWorkout.objects.select_for_update(),
                pk=workout_id,
                user=self.request.user,
            )
            get_object_or_404(
                GymExercise.objects.select_for_update(),
                pk=exercise_id,
                workout_id=workout_id,
            )
            entry = get_object_or_404(
                GymSet.objects.select_for_update(),
                pk=self.object.pk,
                exercise_id=exercise_id,
            )
            entry.delete()
            remaining_sets = (
                GymSet.objects.select_for_update()
                .filter(exercise_id=exercise_id)
                .order_by("number", "pk")
            )

            for number, remaining in enumerate(remaining_sets, start=1):
                if remaining.number != number:
                    remaining.number = number
                    remaining.save(update_fields=["number"])
        return HttpResponseRedirect(redirect_url)