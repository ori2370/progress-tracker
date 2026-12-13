import hashlib
import json

from django.conf import settings
from django.utils import timezone

from ..models import ExerciseDefinition, GymWorkout, WorkoutRoutine


def serialize_set(entry):
    return {
        "id": entry.pk,
        "number": entry.number,
        "set_type": entry.set_type,
        "reps": entry.reps,
        "weight_kg": (
            str(entry.weight_kg)
            if entry.weight_kg is not None
            else None
        ),
        "weight_basis": entry.weight_basis,
        "duration_seconds": entry.duration_seconds,
    }


def serialize_workout(workout, definition_ids, template_ids):
    exercises = []

    for exercise in workout.exercises.all():
        owned_definition = exercise.definition_id in definition_ids

        exercises.append({
            "id": exercise.pk,
            "definition_id": (
                exercise.definition_id if owned_definition else None
            ),
            "name": exercise.name,
            "tracking_mode": exercise.tracking_mode,
            "duration_only": (
                exercise.is_duration_only if owned_definition else False
            ),
            "position": exercise.position,
            "planned_sets": exercise.planned_sets,
            "inclusion": exercise.inclusion,
            "copied_from_template": exercise.copied_from_template,
            "notes": exercise.notes,
            "sets": [
                serialize_set(entry)
                for entry in exercise.sets.all()
            ],
        })

    data = {
        "id": workout.pk,
        "title": workout.title,
        "date": workout.date.isoformat(),
        "start_time": (
            workout.start_time.isoformat()
            if workout.start_time is not None
            else None
        ),
        "status": workout.status,
        "started_at": (
            workout.started_at.isoformat()
            if workout.started_at is not None
            else None
        ),
        "finished_at": (
            workout.finished_at.isoformat()
            if workout.finished_at is not None
            else None
        ),
        "source_template_id": (
            workout.source_template_id
            if workout.source_template_id in template_ids
            else None
        ),
        "notes": workout.notes,
        "exercises": exercises,
    }

    # Used later to detect server changes before syncing an offline edit.
    encoded = json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    data["fingerprint"] = hashlib.sha256(encoded).hexdigest()

    return data


def build_offline_snapshot(user):
    definitions = list(
        ExerciseDefinition.objects.filter(user=user)
        .order_by("name", "equipment", "pk")
    )
    definition_ids = {definition.pk for definition in definitions}

    library = [
        {
            "id": definition.pk,
            "name": definition.name,
            "display_name": str(definition),
            "equipment": definition.equipment,
            "tracking_mode": definition.tracking_mode,
            "duration_only": definition.duration_only,
            "notes": definition.notes,
            "video_url": definition.video_url,
            "goal_weight_kg": (
                str(definition.goal_weight_kg)
                if definition.goal_weight_kg is not None
                else None
            ),
            "goal_weight_basis": definition.goal_weight_basis,
            "goal_reps": definition.goal_reps,
            "weight_progression_enabled": (
                definition.weight_progression_enabled
            ),
            "weight_progression_direction": (
                definition.weight_progression_direction
            ),
        }
        for definition in definitions
    ]

    routines = []
    template_ids = set()

    for routine in (
        WorkoutRoutine.objects.filter(user=user)
        .prefetch_related("templates__exercises")
        .order_by("name", "pk")
    ):
        templates = []

        for template in routine.templates.all():
            entries = list(template.exercises.all())

            # Do not export malformed cross-account template references.
            if any(
                entry.definition_id not in definition_ids
                for entry in entries
            ):
                continue

            template_ids.add(template.pk)
            templates.append({
                "id": template.pk,
                "name": template.name,
                "notes": template.notes,
                "available": bool(entries),
                "exercises": [
                    {
                        "definition_id": entry.definition_id,
                        "position": entry.position,
                        "planned_sets": entry.planned_sets,
                        "target_reps": entry.target_reps,
                        "target_duration_seconds": (
                            entry.target_duration_seconds
                        ),
                    }
                    for entry in entries
                ],
            })

        routines.append({
            "id": routine.pk,
            "name": routine.name,
            "sessions_per_week": routine.sessions_per_week,
            "notes": routine.notes,
            "templates": templates,
        })

    completed = GymWorkout.objects.filter(
        user=user,
        status=GymWorkout.Status.COMPLETED,
        date__lte=timezone.localdate(),
    )
    history_order = (
        "-date",
        "-start_time",
        "-created_at",
        "-pk",
    )

    # Include recent sessions plus history for less frequently used exercises.
    recent_ids = set(
        completed.order_by(*history_order)
        .values_list("pk", flat=True)[:10]
    )

    for definition in definitions:
        recent_ids.update(
            completed.filter(
                exercises__definition_id=definition.pk,
                exercises__sets__isnull=False,
            )
            .distinct()
            .order_by(*history_order)
            .values_list("pk", flat=True)[:3]
        )

    workouts = (
        GymWorkout.objects.filter(user=user)
        .prefetch_related(
            "exercises__sets",
            "exercises__definition",
        )
    )

    def serialize(workout):
        return serialize_workout(
            workout,
            definition_ids,
            template_ids,
        )

    return {
        "schema_version": 1,
        "generated_at": timezone.now().isoformat(),
        "timezone": settings.TIME_ZONE,
        "account": {
            "id": user.pk,
            "username": user.get_username(),
        },
        "definitions": library,
        "routines": routines,
        "active_workouts": [
            serialize(workout)
            for workout in workouts.filter(
                status=GymWorkout.Status.IN_PROGRESS,
            ).order_by(*history_order)
        ],
        "recent_workouts": [
            serialize(workout)
            for workout in workouts.filter(
                pk__in=recent_ids,
            ).order_by(*history_order)
        ],
    }