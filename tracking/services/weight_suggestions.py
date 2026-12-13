from django.db.models import Q

from ..models import ExerciseTrackingMode, GymExercise, GymSet, GymWorkout


def previous_weight_sets(exercise):
    if (
        not exercise.definition_id
        or exercise.tracking_mode != ExerciseTrackingMode.STRENGTH
    ):
        return []

    earlier = (
        Q(workout__date__lt=exercise.workout.date)
        | Q(
            workout__date=exercise.workout.date,
            workout__created_at__lt=exercise.workout.created_at,
        )
    )

    previous = (
        GymExercise.objects.filter(
            earlier,
            definition_id=exercise.definition_id,
            workout__user_id=exercise.workout.user_id,
            workout__status=GymWorkout.Status.COMPLETED,
            tracking_mode=ExerciseTrackingMode.STRENGTH,
            sets__set_type=GymSet.SetType.WORKING,
        )
        .exclude(workout_id=exercise.workout_id)
        .select_related("workout")
        .distinct()
        .order_by(
            "-workout__date",
            "-workout__created_at",
            "-pk",
        )
        .first()
    )

    if previous is None:
        return []

    known_bases = {
        GymSet.WeightBasis.TOTAL,
        GymSet.WeightBasis.PER_SIDE,
        GymSet.WeightBasis.PER_DUMBBELL,
    }

    suggestions = {}

    for entry in GymSet.objects.filter(
        exercise__workout_id=previous.workout_id,
        exercise__workout__user_id=exercise.workout.user_id,
        exercise__definition_id=exercise.definition_id,
        exercise__tracking_mode=ExerciseTrackingMode.STRENGTH,
        set_type=GymSet.SetType.WORKING,
    ).order_by(
        "exercise__position",
        "exercise__pk",
        "number",
        "pk",
    ):
        if (
            entry.weight_kg is None
            or entry.reps is None
            or entry.duration_seconds is not None
            or entry.weight_basis not in known_bases
        ):
            continue

        suggestions[(entry.weight_kg, entry.weight_basis)] = entry

    return list(suggestions.values())