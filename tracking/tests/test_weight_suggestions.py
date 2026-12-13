from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from tracking.models import (
    ExerciseDefinition,
    ExerciseTrackingMode,
    GymExercise,
    GymSet,
    GymWorkout,
)
from tracking.services.weight_suggestions import previous_weight_sets


class WeightSuggestionTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(username="suggestion_owner")
        self.other = User.objects.create_user(username="suggestion_other")
        self.today = timezone.localdate()

        self.definition = ExerciseDefinition.objects.create(
            user=self.owner,
            name="Leg press",
        )
        self.current = self.make_exercise(
            self.today,
            active=True,
        )
        self.client.force_login(self.owner)

    def make_exercise(self, date, *, active=False, user=None):
        user = user or self.owner
        workout_data = {
            "user": user,
            "title": "Test workout",
            "date": date,
        }

        if active:
            workout_data.update({
                "status": GymWorkout.Status.IN_PROGRESS,
                "started_at": timezone.now(),
            })

        workout = GymWorkout.objects.create(**workout_data)

        definition = self.definition
        if user != self.owner:
            definition = ExerciseDefinition.objects.create(
                user=user,
                name="Leg press",
            )

        return GymExercise.objects.create(
            workout=workout,
            definition=definition,
            name="Leg press",
            position=1,
        )

    def add_set(self, exercise, number=1, weight="40.00", basis="total"):
        return GymSet.objects.create(
            exercise=exercise,
            number=number,
            reps=8,
            weight_kg=weight,
            weight_basis=basis,
        )

    def test_uses_latest_earlier_completed_workout(self):
        older = self.make_exercise(self.today - timedelta(days=4))
        self.add_set(older, weight="30.00")

        previous = self.make_exercise(self.today - timedelta(days=2))
        first = self.add_set(previous, weight="40.00", basis="per_side")
        second = self.add_set(
            previous,
            number=2,
            weight="45.00",
            basis="per_side",
        )

        active = self.make_exercise(
            self.today - timedelta(days=1),
            active=True,
        )
        self.add_set(active, weight="90.00")

        future = self.make_exercise(self.today + timedelta(days=1))
        self.add_set(future, weight="100.00")

        self.add_set(self.current, weight="50.00")

        self.assertEqual(
            previous_weight_sets(self.current),
            [first, second],
        )

    def test_unknown_basis_is_not_suggested(self):
        previous = self.make_exercise(self.today - timedelta(days=1))
        self.add_set(previous, basis="")

        self.assertEqual(previous_weight_sets(self.current), [])

    def test_other_users_history_is_not_suggested(self):
        previous = self.make_exercise(
            self.today - timedelta(days=1),
            user=self.other,
        )
        self.add_set(previous)

        self.assertEqual(previous_weight_sets(self.current), [])

    def test_previous_weights_are_suggested_without_prefilling(self):
        previous = self.make_exercise(self.today - timedelta(days=1))
        first = self.add_set(
            previous,
            weight="40.00",
            basis="per_side",
        )
        latest = self.add_set(
            previous,
            number=2,
            weight="45.00",
            basis="per_side",
        )
        latest.reps = 6
        latest.save(update_fields=["reps"])

        response = self.client.get(
            reverse("tracking:gym-sets-log", args=[self.current.pk])
        )

        self.assertEqual(
            response.context["previous_working_weights"],
            {
                "1": {
                    "weight": str(first.weight_kg),
                    "basis": first.weight_basis,
                    "display": first.weight_display,
                    "reps": "8",
                },
                "2": {
                    "weight": str(latest.weight_kg),
                    "basis": latest.weight_basis,
                    "display": latest.weight_display,
                    "reps": "6",
                },
            },
        )

        for row in response.context["set_rows"]:
            self.assertIsNone(row["form"]["weight_kg"].value())
            self.assertIsNone(row["form"]["reps"].value())

        self.assertContains(response, '"weight": "40.00"')
        self.assertContains(response, '"weight": "45.00"')
        self.assertContains(response, "data-weight-suggestions")
        self.assertEqual(self.current.sets.count(), 0)

    def test_timed_and_unlinked_exercises_have_no_weight_suggestion(self):
        previous = self.make_exercise(self.today - timedelta(days=1))
        self.add_set(previous)

        self.current.tracking_mode = ExerciseTrackingMode.DURATION
        self.current.save(update_fields=["tracking_mode"])
        self.assertEqual(previous_weight_sets(self.current), [])

        self.current.tracking_mode = ExerciseTrackingMode.STRENGTH
        self.current.definition = None
        self.current.save(
            update_fields=["tracking_mode", "definition"]
        )
        self.assertEqual(previous_weight_sets(self.current), [])

    def test_personal_bests_are_separated_by_basis(self):
        previous = self.make_exercise(self.today - timedelta(days=1))
        total = self.add_set(previous, weight="80.00", basis="total")
        side = self.add_set(
            previous,
            number=2,
            weight="45.00",
            basis="per_side",
        )
        unknown = self.add_set(
            previous,
            number=3,
            weight="100.00",
            basis="",
        )

        response = self.client.get(
            reverse("tracking:gym-sets-log", args=[self.current.pk])
        )

        self.assertIsNone(response.context["personal_best"])
        self.assertCountEqual(
            response.context["multiple_weight_bests"],
            [total, side, unknown],
        )

    def test_selected_basis_without_set_values_does_not_create_a_set(self):
        response = self.client.post(
            reverse("tracking:gym-sets-log", args=[self.current.pk]),
            {
                "action": "save",
                "sets-TOTAL_FORMS": "3",
                "sets-INITIAL_FORMS": "3",
                "sets-MIN_NUM_FORMS": "0",
                "sets-MAX_NUM_FORMS": "20",
                "sets-0-weight_basis": "per_side",
                "sets-1-weight_basis": "total",
                "sets-2-weight_basis": "total",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.current.sets.count(), 0)
        self.assertContains(
            response,
            "Fill at least one set before saving.",
        )

    def test_warmup_does_not_shift_working_weight_suggestions(self):
        previous = self.make_exercise(self.today - timedelta(days=1))
        warmup = self.add_set(
            previous,
            weight="20.00",
            basis="total",
        )
        warmup.set_type = GymSet.SetType.WARMUP
        warmup.save(update_fields=["set_type"])

        working = self.add_set(
            previous,
            number=2,
            weight="45.00",
            basis="per_side",
        )

        response = self.client.get(
            reverse("tracking:gym-sets-log", args=[self.current.pk])
        )

        self.assertEqual(
            response.context["previous_working_weights"],
            {
                "1": {
                    "weight": str(working.weight_kg),
                    "basis": working.weight_basis,
                    "display": working.weight_display,
                    "reps": "8",
                },
            },
        )

    def test_warmup_is_excluded_from_personal_best(self):
        previous = self.make_exercise(self.today - timedelta(days=1))
        warmup = self.add_set(
            previous,
            weight="100.00",
            basis="total",
        )
        warmup.set_type = GymSet.SetType.WARMUP
        warmup.save(update_fields=["set_type"])

        working = self.add_set(
            previous,
            number=2,
            weight="45.00",
            basis="total",
        )

        response = self.client.get(
            reverse("tracking:gym-sets-log", args=[self.current.pk])
        )

        self.assertEqual(response.context["personal_best"], working)

    def test_warmup_after_last_working_set_is_ignored(self):
        previous = self.make_exercise(self.today - timedelta(days=1))
        working = self.add_set(previous, weight="45.00")
        warmup = self.add_set(
            previous,
            number=2,
            weight="20.00",
        )
        warmup.set_type = GymSet.SetType.WARMUP
        warmup.save(update_fields=["set_type"])

        self.assertEqual(
            previous_weight_sets(self.current),
            [working],
        )

    def test_unknown_basis_does_not_hide_other_known_weights(self):
        previous = self.make_exercise(self.today - timedelta(days=1))
        known = self.add_set(previous, weight="40.00", basis="total")
        self.add_set(
            previous,
            number=2,
            weight="45.00",
            basis="",
        )

        self.assertEqual(previous_weight_sets(self.current), [known])

    def test_duplicate_weights_use_the_latest_reps(self):
        previous = self.make_exercise(self.today - timedelta(days=1))
        self.add_set(previous, weight="50.00")
        latest = self.add_set(previous, number=2, weight="50.00")
        latest.reps = 6
        latest.save(update_fields=["reps"])

        suggestions = previous_weight_sets(self.current)

        self.assertEqual(suggestions, [latest])
        self.assertEqual(suggestions[0].reps, 6)

    def test_unknown_previous_workout_does_not_use_older_weights(self):
        older = self.make_exercise(self.today - timedelta(days=2))
        self.add_set(older, weight="50.00")

        previous = self.make_exercise(self.today - timedelta(days=1))
        self.add_set(previous, weight="40.00", basis="")

        self.assertEqual(previous_weight_sets(self.current), [])
    def test_legacy_duplicate_entries_share_workout_suggestions(self):
        previous = self.make_exercise(
            self.today - timedelta(days=1)
        )
        first = self.add_set(
            previous,
            weight="50.00",
            basis="total",
        )

        duplicate = GymExercise.objects.create(
            workout=previous.workout,
            definition=self.definition,
            name=previous.name,
            position=2,
            tracking_mode=ExerciseTrackingMode.STRENGTH,
        )
        second = self.add_set(
            duplicate,
            weight="45.00",
            basis="total",
        )

        self.assertEqual(
            previous_weight_sets(self.current),
            [first, second],
        )

        response = self.client.get(
            reverse(
                "tracking:gym-sets-log",
                args=[self.current.pk],
            )
        )

        self.assertEqual(
            [
                item["weight"]
                for item in response.context[
                    "previous_working_weights"
                ].values()
            ],
            ["50.00", "45.00"],
        )
        self.assertEqual(previous.workout.exercises.count(), 2)