from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from tracking.models import (
    ExerciseDefinition,
    GymExercise,
    GymSet,
    GymWorkout,
)
from tracking.services.weight_progression import (
    should_suggest_weight_progression,
)


class WeightProgressionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="progression-user",
            password="test-password",
        )
        self.definition = ExerciseDefinition.objects.create(
            user=self.user,
            name="Leg press",
            goal_weight_kg=Decimal("50.00"),
            goal_weight_basis="total",
            goal_reps=8,
        )
        self.today = timezone.localdate()
        workout = GymWorkout.objects.create(
            user=self.user,
            title="Current workout",
            date=self.today,
        )
        self.current = GymExercise.objects.create(
            workout=workout,
            definition=self.definition,
            name="Leg press",
            position=1,
            planned_sets=3,
        )

    def add_history(
        self,
        days_ago,
        *,
        count=3,
        reps=8,
        weight="50.00",
        basis="total",
        inclusion="included",
    ):
        workout = GymWorkout.objects.create(
            user=self.user,
            title="Previous workout",
            date=self.today - timedelta(days=days_ago),
        )
        exercise = GymExercise.objects.create(
            workout=workout,
            definition=self.definition,
            name="Leg press",
            position=1,
            planned_sets=3,
            inclusion=inclusion,
        )

        for number in range(1, count + 1):
            GymSet.objects.create(
                exercise=exercise,
                number=number,
                reps=reps,
                weight_kg=Decimal(weight),
                weight_basis=basis,
                set_type=GymSet.SetType.WORKING,
            )

        return exercise

    def add_qualifying_history(self):
        return [
            self.add_history(days)
            for days in (3, 2, 1)
        ]

    def test_three_qualifying_workouts_show_hint(self):
        self.add_qualifying_history()

        self.assertTrue(
            should_suggest_weight_progression(self.current)
        )

    def test_two_workouts_are_not_enough(self):
        self.add_history(2)
        self.add_history(1)

        self.assertFalse(
            should_suggest_weight_progression(self.current)
        )

    def test_hints_are_optional(self):
        self.add_qualifying_history()
        self.definition.weight_progression_enabled = False

        self.assertFalse(
            should_suggest_weight_progression(self.current)
        )

    def test_incomplete_workout_breaks_streak(self):
        history = self.add_qualifying_history()
        history[-1].sets.filter(number=3).delete()

        # An older qualifying workout must not replace the incomplete one.
        self.add_history(4)

        self.assertFalse(
            should_suggest_weight_progression(self.current)
        )

    def test_warmup_does_not_count_towards_planned_sets(self):
        history = self.add_qualifying_history()
        history[-1].sets.filter(number=3).update(
            set_type=GymSet.SetType.WARMUP,
        )

        self.assertFalse(
            should_suggest_weight_progression(self.current)
        )

    def test_lighter_warmup_does_not_disqualify_workout(self):
        history = self.add_qualifying_history()
        GymSet.objects.create(
            exercise=history[-1],
            number=4,
            reps=5,
            weight_kg=Decimal("20.00"),
            weight_basis="total",
            set_type=GymSet.SetType.WARMUP,
        )

        self.assertTrue(
            should_suggest_weight_progression(self.current)
        )

    def test_low_reps_or_different_basis_break_streak(self):
        history = self.add_qualifying_history()
        recorded = history[-1].sets.get(number=3)

        recorded.reps = 7
        recorded.save(update_fields=["reps"])

        self.assertFalse(
            should_suggest_weight_progression(self.current)
        )

        for basis in ("per_side", ""):
            with self.subTest(basis=basis):
                recorded.reps = 8
                recorded.weight_basis = basis
                recorded.save(
                    update_fields=["reps", "weight_basis"]
                )

                self.assertFalse(
                    should_suggest_weight_progression(self.current)
                )

    def test_changing_goal_weight_resets_qualification(self):
        self.add_qualifying_history()
        self.definition.goal_weight_kg = Decimal("55.00")

        self.assertFalse(
            should_suggest_weight_progression(self.current)
        )

    def test_skipped_or_omitted_exercise_breaks_streak(self):
        self.add_history(4)
        self.add_history(3)
        self.add_history(2)
        latest = self.add_history(1, count=0)

        for inclusion in ("skipped", "omitted"):
            with self.subTest(inclusion=inclusion):
                latest.inclusion = inclusion
                latest.save(update_fields=["inclusion"])

                self.assertFalse(
                    should_suggest_weight_progression(self.current)
                )

    def test_ongoing_future_and_other_user_workouts_are_ignored(self):
        self.add_qualifying_history()

        ongoing = self.add_history(1, count=0)
        ongoing.workout.status = GymWorkout.Status.IN_PROGRESS
        ongoing.workout.started_at = timezone.now()
        ongoing.workout.save(
            update_fields=["status", "started_at"]
        )

        self.add_history(-1, count=0)

        other_user = get_user_model().objects.create_user(
            username="another-progression-user",
            password="test-password",
        )
        other_definition = ExerciseDefinition.objects.create(
            user=other_user,
            name="Leg press",
        )
        other_workout = GymWorkout.objects.create(
            user=other_user,
            title="Other user's workout",
            date=self.today - timedelta(days=1),
        )
        GymExercise.objects.create(
            workout=other_workout,
            definition=other_definition,
            name="Leg press",
            position=1,
        )

        self.assertTrue(
            should_suggest_weight_progression(self.current)
        )
    def test_hints_are_enabled_by_default(self):
        self.assertTrue(self.definition.weight_progression_enabled)

    def test_missing_goal_is_valid_but_shows_no_hint(self):
        self.add_qualifying_history()

        self.definition.goal_weight_kg = None
        self.definition.goal_reps = None
        self.definition.goal_weight_basis = ""
        self.definition.full_clean()

        self.assertFalse(
            should_suggest_weight_progression(self.current)
        )

    def test_unspecified_goal_basis_shows_no_hint(self):
        self.add_qualifying_history()
        self.definition.goal_weight_basis = ""
        self.definition.full_clean()

        self.assertFalse(
            should_suggest_weight_progression(self.current)
        )

    def test_lowering_working_weight_prevents_hint(self):
        history = self.add_qualifying_history()
        history[-1].sets.filter(number=3).update(
            weight_kg=Decimal("45.00"),
        )

        self.assertFalse(
            should_suggest_weight_progression(self.current)
        )
    def test_migration_enables_existing_strength_exercises(self):
        from importlib import import_module

        from django.apps import apps
        from django.db import connection

        self.definition.weight_progression_enabled = False
        self.definition.save(
            update_fields=["weight_progression_enabled"]
        )

        without_goal = ExerciseDefinition.objects.create(
            user=self.user,
            name="Exercise without a goal",
            weight_progression_enabled=False,
        )
        timed = ExerciseDefinition.objects.create(
            user=self.user,
            name="Stretch",
            tracking_mode="duration",
            duration_only=True,
            weight_progression_enabled=False,
        )

        migration = import_module(
            "tracking.migrations.0024_default_weight_progression"
        )

        with connection.schema_editor(atomic=False) as editor:
            migration.enable_existing_strength_hints(apps, editor)

        self.definition.refresh_from_db()
        without_goal.refresh_from_db()
        timed.refresh_from_db()

        self.assertTrue(self.definition.weight_progression_enabled)
        self.assertTrue(without_goal.weight_progression_enabled)
        self.assertFalse(timed.weight_progression_enabled)
    def test_assistance_progression_requires_the_full_goal(self):
        self.definition.weight_progression_direction = (
            ExerciseDefinition.ProgressionDirection.DECREASE_ASSISTANCE
        )
        history = self.add_qualifying_history()

        self.assertTrue(
            should_suggest_weight_progression(self.current)
        )

        # More assistance on one working set breaks qualification.
        history[-1].sets.filter(number=3).update(
            weight_kg=Decimal("55.00"),
        )
        self.assertFalse(
            should_suggest_weight_progression(self.current)
        )

        # Matching assistance but insufficient reps also fails.
        history[-1].sets.filter(number=3).update(
            weight_kg=Decimal("50.00"),
            reps=7,
        )
        self.assertFalse(
            should_suggest_weight_progression(self.current)
        )

    def test_zero_assistance_has_no_decrease_hint(self):
        self.definition.weight_progression_direction = (
            ExerciseDefinition.ProgressionDirection.DECREASE_ASSISTANCE
        )
        self.definition.goal_weight_kg = Decimal("0.00")
        for days in (3, 2, 1):
            self.add_history(days, weight="0.00")

        self.assertFalse(
            should_suggest_weight_progression(self.current)
        )

    def test_assistance_hint_uses_the_correct_wording(self):
        from django.template.loader import render_to_string

        self.definition.weight_progression_direction = (
            ExerciseDefinition.ProgressionDirection.DECREASE_ASSISTANCE
        )
        self.add_qualifying_history()

        html = render_to_string(
            "tracking/exercise_progress.html",
            {
                "exercise_definition": self.definition,
                "suggest_weight_progression": (
                    should_suggest_weight_progression(self.current)
                ),
            },
        )

        self.assertIn("Consider reducing the assistance.", html)
        self.assertNotIn("Consider increasing the weight.", html)
        self.assertIn("Weight represents assistance.", html)

    def test_legacy_creation_form_defaults_to_increase(self):
        from tracking.forms.gym import ExerciseDefinitionForm

        form = ExerciseDefinitionForm(
            user=self.user,
            data={
                "name": "Legacy creation",
                "tracking_mode": "strength",
                "equipment": "",
            },
        )

        self.assertTrue(form.is_valid(), form.errors.as_json())
        saved = form.save()

        self.assertEqual(
            saved.weight_progression_direction,
            ExerciseDefinition.ProgressionDirection.INCREASE,
        )

    def test_legacy_edit_preserves_assistance_direction(self):
        from tracking.forms.gym import ExerciseDefinitionForm

        self.definition.weight_progression_direction = (
            ExerciseDefinition.ProgressionDirection.DECREASE_ASSISTANCE
        )
        self.definition.save(
            update_fields=["weight_progression_direction"]
        )

        form = ExerciseDefinitionForm(
            user=self.user,
            instance=self.definition,
            data={
                "name": self.definition.name,
                "tracking_mode": "strength",
                "equipment": self.definition.equipment,
                "goal_weight_kg": "50.00",
                "goal_weight_basis": "total",
                "goal_reps": "8",
            },
        )

        self.assertTrue(form.is_valid(), form.errors.as_json())
        saved = form.save()

        self.assertEqual(
            saved.weight_progression_direction,
            ExerciseDefinition.ProgressionDirection.DECREASE_ASSISTANCE,
        )