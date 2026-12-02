from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from tracking.models import (
    ExerciseDefinition,
    GymExercise,
    GymSet,
    GymWorkout,
)
from tracking.services.training_progress import get_training_progress


class TrainingProgressTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(username="progress_owner")
        self.other = User.objects.create_user(username="progress_other")
        self.today = timezone.localdate()
        self.definition = ExerciseDefinition.objects.create(
            user=self.owner,
            name="Leg press",
        )
        self.url = reverse("tracking:gym-progress")
        self.client.force_login(self.owner)

    def make_exercise(
        self,
        *,
        days_ago=0,
        user=None,
        definition=None,
        status="completed",
        inclusion="included",
        mode="strength",
    ):
        workout = GymWorkout.objects.create(
            user=user or self.owner,
            title="Test workout",
            date=self.today - timedelta(days=days_ago),
            status=status,
            started_at=(
                timezone.now() if status == "in_progress" else None
            ),
        )
        return GymExercise.objects.create(
            workout=workout,
            definition=definition or self.definition,
            name="Test exercise",
            position=1,
            inclusion=inclusion,
            tracking_mode=mode,
        )

    def add_set(self, exercise, **changes):
        data = {
            "exercise": exercise,
            "number": exercise.sets.count() + 1,
            "reps": 8,
            "weight_kg": Decimal("40.00"),
            "weight_basis": "total",
        }
        data.update(changes)
        return GymSet.objects.create(**data)

    def test_page_requires_login_and_rejects_another_users_exercise(self):
        private = ExerciseDefinition.objects.create(
            user=self.other,
            name="Private exercise",
        )

        response = self.client.get(
            self.url,
            {"exercise": private.pk},
        )
        self.assertEqual(response.status_code, 404)

        self.client.logout()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith("/account/login/"))

    def test_summary_excludes_warmups_active_future_and_other_users_sets(self):
        exercise = self.make_exercise()
        self.add_set(exercise)
        self.add_set(exercise, set_type="warmup")

        for changes in [
            {"status": "in_progress"},
            {"days_ago": -1},
            {"inclusion": "omitted"},
        ]:
            self.add_set(self.make_exercise(**changes))

        private = ExerciseDefinition.objects.create(
            user=self.other,
            name="Private exercise",
        )
        self.add_set(
            self.make_exercise(user=self.other, definition=private)
        )

        result = get_training_progress(self.owner)

        self.assertEqual(result["summary"]["working_sets"], 1)
        self.assertEqual(result["summary"]["exercises"], 1)
        # Completed workouts count even if they have no included working sets.
        self.assertEqual(result["summary"]["workouts"], 2)

    def test_selected_exercise_scopes_summary_and_keeps_workout_links(self):
        selected = self.make_exercise()
        self.add_set(selected, reps=8)
        self.add_set(selected, reps=7)
        self.add_set(selected, set_type="warmup", reps=20)

        another_definition = ExerciseDefinition.objects.create(
            user=self.owner,
            name="Bench press",
        )
        self.add_set(
            self.make_exercise(definition=another_definition),
            reps=12,
        )

        response = self.client.get(
            self.url,
            {"exercise": self.definition.pk},
        )

        self.assertEqual(response.status_code, 200)
        summary = response.context["summary"]
        self.assertEqual(summary["workouts"], 1)
        self.assertEqual(summary["working_sets"], 2)
        self.assertEqual(summary["reps"], 15)
        self.assertContains(response, "Workouts with this exercise")
        self.assertContains(
            response,
            reverse(
                "tracking:gym-workout-detail",
                args=[selected.workout_id],
            ),
        )

    def test_chart_separates_weight_bases_and_uses_reps_to_break_ties(self):
        exercise = self.make_exercise()
        self.add_set(exercise, weight_kg="50.00", reps=6)
        best = self.add_set(exercise, weight_kg="50.00", reps=8)
        self.add_set(
            exercise,
            weight_kg="80.00",
            set_type="warmup",
        )
        self.add_set(
            exercise,
            weight_kg="25.00",
            weight_basis="per_side",
        )
        self.add_set(
            exercise,
            weight_kg="30.00",
            weight_basis="",
        )

        result = get_training_progress(
            self.owner,
            definition=self.definition,
        )
        charts = {
            chart["title"]: chart
            for chart in result["exercise_charts"]
        }

        self.assertEqual(len(charts), 3)
        total_points = charts["Total weight"]["points"]
        self.assertEqual(len(total_points), 1)
        self.assertEqual(total_points[0]["value"], Decimal("50.00"))
        self.assertEqual(total_points[0]["result"], best.performance_display)
        self.assertIn("Weight per side", charts)
        self.assertIn("Weight - basis not recorded", charts)

    def test_bodyweight_and_duration_use_their_own_metrics(self):
        bodyweight = self.make_exercise(days_ago=1)
        self.add_set(bodyweight, weight_kg=0, reps=10)
        self.add_set(bodyweight, weight_kg=0, reps=14)

        timed = self.make_exercise(mode="duration")
        self.add_set(
            timed,
            reps=None,
            weight_kg=None,
            weight_basis="",
            duration_seconds=90,
        )
        self.add_set(
            timed,
            reps=None,
            weight_kg=None,
            weight_basis="",
            duration_seconds=120,
        )

        result = get_training_progress(
            self.owner,
            definition=self.definition,
        )
        charts = {
            chart["title"]: chart
            for chart in result["exercise_charts"]
        }

        self.assertEqual(
            charts["Bodyweight reps"]["points"][0]["value"],
            14,
        )
        self.assertEqual(
            charts["Longest working duration"]["points"][0]["value"],
            120,
        )

    def test_weekly_chart_starts_at_first_workout_and_preserves_later_gaps(self):
        self.make_exercise(days_ago=21)
        self.make_exercise()

        result = get_training_progress(self.owner, period="90")
        points = result["weekly_chart"]["points"]
        first_date = self.today - timedelta(days=21)
        expected_week = first_date - timedelta(days=first_date.weekday())

        self.assertEqual(points[0]["date"], expected_week)
        self.assertEqual([point["value"] for point in points], [1, 0, 0, 1])
        self.assertTrue(points[-1]["is_current_week"])

    def test_period_boundary_and_invalid_period_fallback(self):
        self.add_set(self.make_exercise(days_ago=29))
        self.add_set(self.make_exercise(days_ago=30))

        result = get_training_progress(
            self.owner,
            period="30",
            definition=self.definition,
        )
        self.assertEqual(result["summary"]["working_sets"], 1)
        self.assertEqual(
            len(result["exercise_charts"][0]["points"]),
            1,
        )

        fallback = get_training_progress(self.owner, period="invalid")
        self.assertEqual(fallback["period"], "90")

    def test_empty_history_renders_without_errors(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["summary"]["workouts"], 0)
        self.assertEqual(response.context["summary"]["working_sets"], 0)

        response = self.client.get(
            self.url,
            {"exercise": self.definition.pk},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "No completed working sets for this exercise",
        )
    def test_rep_trend_tracks_reps_at_the_plotted_weight(self):
        earlier = self.make_exercise(days_ago=7)
        self.add_set(earlier, weight_kg="50.00", reps=6)
        self.add_set(earlier, weight_kg="30.00", reps=15)

        latest = self.make_exercise()
        self.add_set(latest, weight_kg="50.00", reps=8)
        self.add_set(latest, weight_kg="30.00", reps=20)

        result = get_training_progress(
            self.owner,
            definition=self.definition,
        )
        chart = result["exercise_charts"][0]

        self.assertEqual(
            [point["value"] for point in chart["points"]],
            [Decimal("50.00"), Decimal("50.00")],
        )
        self.assertEqual(
            [point["value"] for point in chart["rep_chart"]["points"]],
            [6, 8],
        )

        response = self.client.get(
            self.url,
            {"exercise": self.definition.pk},
        )
        self.assertContains(response, "Reps at that weight")