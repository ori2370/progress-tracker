from django.db.models import Q
from django.utils import timezone

from ..models import ExerciseTrackingMode, GymSet, GymWorkout


def should_suggest_weight_progression(exercise):
    definition = exercise.definition

    if (
        definition is None
        or definition.user_id != exercise.workout.user_id
        or not definition.weight_progression_enabled
        or definition.weight_progression_direction not in (
            definition.ProgressionDirection.values
        )
        or definition.tracking_mode != ExerciseTrackingMode.STRENGTH
        or exercise.tracking_mode != ExerciseTrackingMode.STRENGTH
        or definition.duration_only
        or definition.goal_weight_kg is None
        or definition.goal_weight_kg <= 0
        or definition.goal_reps is None
        or definition.goal_weight_basis not in {
            "total",
            "per_side",
            "dumbbell",
        }
    ):
        return False

    workout = exercise.workout
    earlier = (
        Q(date__lt=workout.date)
        | Q(
            date=workout.date,
            created_at__lt=workout.created_at,
        )
    )

    previous_workouts = list(
        GymWorkout.objects.filter(
            earlier,
            user_id=workout.user_id,
            status=GymWorkout.Status.COMPLETED,
            date__lte=timezone.localdate(),
            exercises__definition_id=definition.pk,
        )
        .exclude(pk=workout.pk)
        .distinct()
        .order_by("-date", "-created_at", "-pk")
        .prefetch_related("exercises__sets")[:3]
    )

    if len(previous_workouts) < 3:
        return False

    for previous in previous_workouts:
        entries = [
            entry
            for entry in previous.exercises.all()
            if entry.definition_id == definition.pk
        ]

        # Older duplicate entries must not create an ambiguous result.
        if len(entries) != 1:
            return False

        entry = entries[0]

        if (
            entry.inclusion != "included"
            or entry.tracking_mode != ExerciseTrackingMode.STRENGTH
        ):
            return False

        working_sets = [
            recorded
            for recorded in entry.sets.all()
            if recorded.set_type == GymSet.SetType.WORKING
        ]

        if len(working_sets) < entry.planned_sets:
            return False

        for recorded in working_sets:
            if (
                recorded.duration_seconds is not None
                or recorded.weight_kg != definition.goal_weight_kg
                or recorded.weight_basis != definition.goal_weight_basis
                or recorded.reps is None
                or recorded.reps < definition.goal_reps
            ):
                return False

    return True
