import hashlib
import json
import re
from uuid import UUID

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from django.shortcuts import get_object_or_404

from ..models import (
    ExerciseDefinition,
    GymExercise,
    GymSet,
    GymWorkout,
    OfflineOperation,
    WorkoutTemplate,
)
from .offline_snapshot import serialize_set, serialize_workout


class OfflineSyncConflict(Exception):
    pass


def workout_state(user, workout_id):
    definition_ids = set(
        ExerciseDefinition.objects.filter(user=user)
        .values_list("pk", flat=True)
    )

    template_ids = {
        template.pk
        for template in (
            WorkoutTemplate.objects.filter(routine__user=user)
            .prefetch_related("exercises")
        )
        if all(
            entry.definition_id in definition_ids
            for entry in template.exercises.all()
        )
    }

    workout = get_object_or_404(
        GymWorkout.objects.prefetch_related(
            "exercises__sets",
            "exercises__definition",
        ),
        pk=workout_id,
        user=user,
    )

    return serialize_workout(
        workout,
        definition_ids,
        template_ids,
    )


@transaction.atomic
def sync_workout_sets(user, payload, *, expected_exercise=None):
    if not isinstance(payload, dict):
        raise ValidationError("Expected a JSON object.")
    if payload.get("action") == "reconcile_sets":
        original = payload.get("original")
        expected = payload.get("expected_exercise")

        if (
            not isinstance(original, dict)
            or original.get("action") not in {
                "add_sets",
                "delete_sets",
                "set_inclusion",
            }
            or not isinstance(expected, dict)
        ):
            raise ValidationError("Invalid reconciliation request.")

        return sync_workout_sets(
            user,
            original,
            expected_exercise=expected,
        )
    if payload.get("action") == "delete_sets":
        return sync_deleted_sets(
            user,
            payload,
            expected_exercise=expected_exercise,
        )
    if payload.get("action") == "set_inclusion":
        return sync_workout_inclusion(
            user,
            payload,
            expected_exercise=expected_exercise,
        )
    if payload.get("action") != "add_sets":
        raise ValidationError("Unsupported offline action.")

    if str(payload.get("account_id")) != str(user.pk):
        raise OfflineSyncConflict(
            "The saved entries belong to a different account."
        )

    try:
        operation_id = UUID(payload["operation_id"])
    except (KeyError, ValueError, TypeError, AttributeError):
        raise ValidationError("A valid operation ID is required.")

    request_hash = hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()

    # Serialize offline requests from this account, including receipt creation.
    get_user_model().objects.select_for_update().get(pk=user.pk)

    receipt = OfflineOperation.objects.filter(
        user=user,
        operation_id=operation_id,
    ).first()

    if receipt is not None:
        if receipt.request_hash != request_hash:
            raise OfflineSyncConflict(
                "This operation ID was already used for different entries."
            )
        return receipt.response

    exercise_id = payload.get("exercise_id")

    if (
        not isinstance(exercise_id, int)
        or isinstance(exercise_id, bool)
        or exercise_id < 1
    ):
        raise ValidationError("A valid exercise ID is required.")

    exercise_reference = get_object_or_404(
        GymExercise,
        pk=exercise_id,
        workout__user=user,
    )

    workout = get_object_or_404(
        GymWorkout.objects.select_for_update(),
        pk=exercise_reference.workout_id,
        user=user,
    )
    exercise = get_object_or_404(
        GymExercise.objects.select_for_update(),
        pk=exercise_id,
        workout=workout,
    )

    if not workout.is_in_progress:
        raise OfflineSyncConflict(
            "This workout has already been completed. "
            "Your local entries have not been applied."
        )

    if exercise.inclusion != GymExercise.Inclusion.INCLUDED:
        raise OfflineSyncConflict(
            "This exercise is currently skipped or hidden. "
            "Restore it before syncing these entries."
        )

    fingerprint = payload.get("base_fingerprint")

    if (
        not isinstance(fingerprint, str)
        or not re.fullmatch(r"[a-f0-9]{64}", fingerprint)
    ):
        raise ValidationError("A valid workout fingerprint is required.")

    current = workout_state(user, workout.pk)

    if fingerprint != current["fingerprint"]:
        current_exercise = next(
            (
                entry
                for entry in current["exercises"]
                if entry["id"] == exercise.pk
            ),
            None,
        )

        if (
            not isinstance(expected_exercise, dict)
            or expected_exercise != current_exercise
        ):
            raise OfflineSyncConflict(
                "This exercise changed on the server. "
                "Your pending changes have been kept for review."
            )

    rows = payload.get("sets")

    if not isinstance(rows, list) or not 1 <= len(rows) <= 20:
        raise ValidationError("Send between one and twenty filled entries.")

    allowed_fields = {
        "set_type",
        "reps",
        "weight_kg",
        "weight_basis",
        "duration_seconds",
    }
    last_number = (
        exercise.sets.aggregate(last=Max("number"))["last"]
        or 0
    )

    if last_number + len(rows) > 32767:
        raise ValidationError(
            "This exercise has reached the maximum number of sets."
        )

    created = []

    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict) or set(row) - allowed_fields:
            raise ValidationError("An entry contains unsupported fields.")

        for field in ("reps", "duration_seconds"):
            value = row.get(field)
            if value is not None and (
                not isinstance(value, int)
                or isinstance(value, bool)
            ):
                raise ValidationError(
                    f"{field} must be a whole number."
                )

        weight = row.get("weight_kg")

        if weight is not None and not isinstance(weight, str):
            raise ValidationError("Send weight as a decimal string.")

        set_type = row.get("set_type", GymSet.SetType.WORKING)

        if (
            exercise.is_duration_only
            and set_type != GymSet.SetType.WORKING
        ):
            raise ValidationError(
                "Duration-only activities do not use warm-up entries."
            )

        entry = GymSet(
            exercise=exercise,
            number=last_number + index,
            set_type=set_type,
            reps=row.get("reps"),
            weight_kg=weight,
            weight_basis=row.get("weight_basis", ""),
            duration_seconds=row.get("duration_seconds"),
        )
        entry.full_clean()
        entry.save()
        created.append(serialize_set(entry))

    updated = workout_state(user, workout.pk)

    result = {
        "operation_id": str(operation_id),
        "workout_id": workout.pk,
        "exercise_id": exercise.pk,
        "created_sets": created,
        "workout_fingerprint": updated["fingerprint"],
        "workout": updated,
    }

    OfflineOperation.objects.create(
        user=user,
        operation_id=operation_id,
        request_hash=request_hash,
        response=result,
    )

    return result
@transaction.atomic
def sync_deleted_sets(user, payload, *, expected_exercise=None):
    if str(payload.get("account_id")) != str(user.pk):
        raise OfflineSyncConflict(
            "The saved deletion belongs to a different account."
        )

    try:
        operation_id = UUID(payload["operation_id"])
    except (KeyError, ValueError, TypeError, AttributeError):
        raise ValidationError("A valid operation ID is required.")

    request_hash = hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()

    get_user_model().objects.select_for_update().get(pk=user.pk)

    receipt = OfflineOperation.objects.filter(
        user=user,
        operation_id=operation_id,
    ).first()

    if receipt is not None:
        if receipt.request_hash != request_hash:
            raise OfflineSyncConflict(
                "This operation ID was already used for different entries."
            )
        return receipt.response

    exercise_id = payload.get("exercise_id")
    set_ids = payload.get("set_ids")

    if (
        not isinstance(exercise_id, int)
        or isinstance(exercise_id, bool)
        or exercise_id < 1
    ):
        raise ValidationError("A valid exercise ID is required.")

    if (
        not isinstance(set_ids, list)
        or not 1 <= len(set_ids) <= 20
        or any(
            not isinstance(value, int)
            or isinstance(value, bool)
            or value < 1
            for value in set_ids
        )
        or len(set(set_ids)) != len(set_ids)
    ):
        raise ValidationError("Send between one and twenty distinct set IDs.")

    reference = get_object_or_404(
        GymExercise,
        pk=exercise_id,
        workout__user=user,
    )
    workout = get_object_or_404(
        GymWorkout.objects.select_for_update(),
        pk=reference.workout_id,
        user=user,
    )
    exercise = get_object_or_404(
        GymExercise.objects.select_for_update(),
        pk=exercise_id,
        workout=workout,
    )

    if not workout.is_in_progress:
        raise OfflineSyncConflict(
            "This workout has already been completed. "
            "Your saved deletion has not been applied."
        )

    fingerprint = payload.get("base_fingerprint")

    if (
        not isinstance(fingerprint, str)
        or not re.fullmatch(r"[a-f0-9]{64}", fingerprint)
    ):
        raise ValidationError("A valid workout fingerprint is required.")

    current = workout_state(user, workout.pk)

    if fingerprint != current["fingerprint"]:
        current_exercise = next(
            (
                entry
                for entry in current["exercises"]
                if entry["id"] == exercise.pk
            ),
            None,
        )

        if (
            not isinstance(expected_exercise, dict)
            or expected_exercise != current_exercise
        ):
            raise OfflineSyncConflict(
                "This exercise changed on the server. "
                "Your pending changes have been kept for review."
            )

    entries = list(
        GymSet.objects.select_for_update()
        .filter(exercise=exercise, pk__in=set_ids)
        .order_by("number", "pk")
    )

    if len(entries) != len(set_ids):
        raise ValidationError(
            "One or more entries do not belong to this exercise."
        )

    for entry in entries:
        entry.delete()

    remaining = list(
        GymSet.objects.select_for_update()
        .filter(exercise=exercise)
        .order_by("number", "pk")
    )

    for number, entry in enumerate(remaining, start=1):
        if entry.number != number:
            entry.number = number
            entry.save(update_fields=["number"])

    updated = workout_state(user, workout.pk)

    result = {
        "operation_id": str(operation_id),
        "workout_id": workout.pk,
        "exercise_id": exercise.pk,
        "created_sets": [],
        "deleted_set_ids": set_ids,
        "remaining_sets": [
            serialize_set(entry)
            for entry in remaining
        ],
        "workout_fingerprint": updated["fingerprint"],
        "workout": updated,
    }

    OfflineOperation.objects.create(
        user=user,
        operation_id=operation_id,
        request_hash=request_hash,
        response=result,
    )

    return result
@transaction.atomic
def sync_workout_inclusion(user, payload, *, expected_exercise=None):
    if str(payload.get("account_id")) != str(user.pk):
        raise OfflineSyncConflict(
            "The saved change belongs to a different account."
        )

    try:
        operation_id = UUID(payload["operation_id"])
    except (KeyError, ValueError, TypeError, AttributeError):
        raise ValidationError("A valid operation ID is required.")

    inclusion = payload.get("inclusion")

    if inclusion not in GymExercise.Inclusion.values:
        raise ValidationError("Choose a valid exercise action.")

    request_hash = hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()

    get_user_model().objects.select_for_update().get(pk=user.pk)

    receipt = OfflineOperation.objects.filter(
        user=user,
        operation_id=operation_id,
    ).first()

    if receipt is not None:
        if receipt.request_hash != request_hash:
            raise OfflineSyncConflict(
                "This operation ID was already used for a different change."
            )
        return receipt.response

    exercise_id = payload.get("exercise_id")

    if (
        not isinstance(exercise_id, int)
        or isinstance(exercise_id, bool)
        or exercise_id < 1
    ):
        raise ValidationError("A valid exercise ID is required.")

    reference = get_object_or_404(
        GymExercise,
        pk=exercise_id,
        workout__user=user,
    )
    workout = get_object_or_404(
        GymWorkout.objects.select_for_update(),
        pk=reference.workout_id,
        user=user,
    )
    exercise = get_object_or_404(
        GymExercise.objects.select_for_update(),
        pk=exercise_id,
        workout=workout,
    )

    if not workout.is_in_progress:
        raise OfflineSyncConflict(
            "This workout has already been completed. "
            "Your pending change has been kept."
        )

    fingerprint = payload.get("base_fingerprint")

    if (
        not isinstance(fingerprint, str)
        or not re.fullmatch(r"[a-f0-9]{64}", fingerprint)
    ):
        raise ValidationError("A valid workout fingerprint is required.")

    current = workout_state(user, workout.pk)

    if fingerprint != current["fingerprint"]:
        current_exercise = next(
            (
                entry
                for entry in current["exercises"]
                if entry["id"] == exercise.pk
            ),
            None,
        )

        if (
            not isinstance(expected_exercise, dict)
            or expected_exercise != current_exercise
        ):
            raise OfflineSyncConflict(
                "This exercise changed on the server. "
                "Your pending change has been kept for review."
            )

    if exercise.sets.exists():
        raise ValidationError(
            "This exercise has recorded entries. "
            "Remove them before changing its inclusion."
        )

    exercise.inclusion = inclusion
    exercise.save(update_fields=["inclusion"])

    updated = workout_state(user, workout.pk)

    result = {
        "operation_id": str(operation_id),
        "workout_id": workout.pk,
        "exercise_id": exercise.pk,
        "created_sets": [],
        "exercise_inclusion": inclusion,
        "workout_fingerprint": updated["fingerprint"],
        "workout": updated,
    }

    OfflineOperation.objects.create(
        user=user,
        operation_id=operation_id,
        request_hash=request_hash,
        response=result,
    )

    return result