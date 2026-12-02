from collections import defaultdict
from datetime import timedelta
from django.db.models import Q
from django.utils import timezone

from ..models import ExerciseDefinition, GymSet, GymWorkout


PERIODS = [
    ("30", "Last 30 days"),
    ("90", "Last 90 days"),
    ("365", "Last year"),
    ("all", "All time"),
]


def make_chart(title, unit, points):
    """Build SVG coordinates while retaining the original result details."""
    if not points:
        return None

    maximum = max(float(point["value"]) for point in points)
    scale = maximum or 1
    first_date = points[0]["date"]
    span = max((points[-1]["date"] - first_date).days, 1)

    plotted = []

    for point in points:
        plotted.append({
            **point,
            "x": f"{48 + (point['date'] - first_date).days / span * 544:.2f}",
            "y": f"{190 - float(point['value']) / scale * 160:.2f}",
        })

    return {
        "title": title,
        "unit": unit,
        "maximum": f"{maximum:g}",
        "points": plotted,
        "line": " ".join(
            f"{point['x']},{point['y']}"
            for point in plotted
        ),
        "first_date": points[0]["date"],
        "last_date": points[-1]["date"],
    }


def get_training_progress(user, period="90", definition=None):
    today = timezone.localdate()
    valid_periods = {value for value, _ in PERIODS}
    period = period if period in valid_periods else "90"

    start = (
        today - timedelta(days=int(period) - 1)
        if period != "all"
        else None
    )

    workouts = GymWorkout.objects.filter(
        user=user,
        status=GymWorkout.Status.COMPLETED,
        date__lte=today,
    )

    if start:
        workouts = workouts.filter(date__gte=start)

    # Check both owners so an inconsistent link cannot expose another user's data.
    duration_only_activity = Q(
        exercise__tracking_mode="duration",
        exercise__definition__duration_only=True,
    )

    sets = GymSet.objects.filter(
        Q(set_type=GymSet.SetType.WORKING) | duration_only_activity,
        exercise__workout__in=workouts,
        exercise__inclusion="included",
    ).select_related(
        "exercise__workout",
        "exercise__definition",
    )

    definitions = ExerciseDefinition.objects.filter(
        user=user,
        workout_entries__sets__in=sets,
    ).distinct()

    summary_sets = sets

    if definition is not None:
        summary_sets = sets.filter(
            exercise__definition=definition,
            exercise__definition__user=user,
        )

    summary = {
        "workouts": (
            summary_sets.values("exercise__workout_id").distinct().count()
            if definition is not None
            else workouts.count()
        ),
        "working_sets": summary_sets.exclude(
            duration_only_activity,
        ).count(),
        "duration_entry_count": summary_sets.filter(
            duration_only_activity,
        ).count(),
        "exercises": definitions.count(),
        "reps": sum(
            summary_sets.filter(
                reps__isnull=False,
            ).values_list("reps", flat=True)
        ),
        "duration_seconds": sum(
            summary_sets.filter(
                duration_seconds__isnull=False,
            ).values_list("duration_seconds", flat=True)
        ),
        "is_timed": (
            definition is not None
            and definition.tracking_mode == "duration"
        ),
    }

    # Show empty weeks too, so gaps in training remain visible.
    workout_dates = list(
        workouts.order_by("date").values_list("date", flat=True)
    )
    first_recorded_date = (
        GymWorkout.objects.filter(
            user=user,
            status=GymWorkout.Status.COMPLETED,
            date__lte=today,
        )
        .order_by("date")
        .values_list("date", flat=True)
        .first()
    )

    first_day = max(
        start or first_recorded_date or today,
        first_recorded_date or today,
    )
    first_week = first_day - timedelta(days=first_day.weekday())
    current_week = today - timedelta(days=today.weekday())

    weekly_counts = defaultdict(int)

    for workout_date in workout_dates:
        week = workout_date - timedelta(days=workout_date.weekday())
        weekly_counts[week] += 1

    weekly_points = []
    week = first_week

    while week <= current_week:
        weekly_points.append({
            "date": week,
            "value": weekly_counts[week],
            "is_current_week": week == current_week,
        })
        week += timedelta(days=7)

    weekly_chart = make_chart(
        "Completed workouts per week",
        "workouts",
        weekly_points,
    )

    charts = []

    if definition is not None:
        selected_sets = sets.filter(
            exercise__definition=definition,
            exercise__definition__user=user,
        ).order_by(
            "exercise__workout__date",
            "exercise__workout__created_at",
            "exercise__workout_id",
            "number",
        )

        # Separate duration, bodyweight, and each recorded weight basis.
        best_per_workout = {}

        for entry in selected_sets:
            workout = entry.exercise.workout
            if entry.exercise.is_duration_only:
                key = ("activity", workout.pk)
                previous = best_per_workout.get(key)
                total = (
                    (previous[0][0] if previous else 0)
                    + (entry.duration_seconds or 0)
                )
                entry.activity_total = total
                best_per_workout[key] = ((total,), entry)
                continue
            if entry.duration_seconds is not None:
                group = "duration"
                rank = (entry.duration_seconds,)
            elif entry.weight_kg == 0:
                group = "bodyweight"
                rank = (entry.reps,)
            else:
                group = f"weight:{entry.weight_basis}"
                rank = (entry.weight_kg, entry.reps)

            key = (group, workout.pk)
            previous = best_per_workout.get(key)

            if previous is None or rank > previous[0]:
                best_per_workout[key] = (rank, entry)

        grouped_entries = defaultdict(list)

        for (group, _), (_, entry) in best_per_workout.items():
            grouped_entries[group].append(entry)

        basis_labels = {
            "total": "Total weight",
            "per_side": "Weight per side",
            "dumbbell": "Weight per dumbbell",
            "": "Weight - basis not recorded",
        }

        for group in sorted(grouped_entries):
            entries = sorted(
                grouped_entries[group],
                key=lambda entry: (
                    entry.exercise.workout.date,
                    entry.exercise.workout.created_at,
                    entry.exercise.workout_id,
                ),
            )
            points = []

            for entry in entries:
                workout = entry.exercise.workout
                value = (
                    entry.activity_total
                    if group == "activity"
                    else entry.duration_seconds
                    if group == "duration"
                    else entry.reps
                    if group == "bodyweight"
                    else entry.weight_kg
                )

                points.append({
                    "date": workout.date,
                    "value": value,
                    "workout": workout,
                    "result": (
                        GymSet(duration_seconds=value).duration_display
                        if group == "activity"
                        else entry.performance_display
                    ),
                })

            if group == "activity":
                title, unit = "Total activity duration", "seconds"
            elif group == "duration":
                title, unit = "Longest working duration", "seconds"
            elif group == "bodyweight":
                title, unit = "Bodyweight reps", "reps"
            else:
                basis = group.removeprefix("weight:")
                title, unit = basis_labels.get(basis, basis), "kg"

            chart = make_chart(title, unit, points)

            if group.startswith("weight:"):
                rep_points = [
                    {
                        "date": entry.exercise.workout.date,
                        "value": entry.reps,
                        "workout": entry.exercise.workout,
                        "result": entry.performance_display,
                    }
                    for entry in entries
                ]
                chart["rep_chart"] = make_chart(
                    "Reps at that weight",
                    "reps",
                    rep_points,
                )

            charts.append(chart)

    return {
        "period": period,
        "period_options": PERIODS,
        "summary": summary,
        "definitions": definitions,
        "selected_definition": definition,
        "weekly_chart": weekly_chart,
        "exercise_charts": charts,
    }