from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from tracking.models import ExerciseDefinition, GymExercise, GymSet, GymWorkout
from tracking.services.training_progress import get_training_progress


class DurationOnlyTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="duration_only_owner",
        )
        self.definition = ExerciseDefinition.objects.create(
            user=self.user,
            name="Stretch",
            tracking_mode="duration",
            duration_only=True,
        )
        self.workout = GymWorkout.objects.create(
            user=self.user,
            title="Test workout",
            date=timezone.localdate(),
        )
        self.exercise = GymExercise.objects.create(
            workout=self.workout,
            definition=self.definition,
            name="Stretch",
            tracking_mode="duration",
            position=1,
        )
        self.url = reverse(
            "tracking:gym-sets-log",
            args=[self.exercise.pk],
        )
        self.client.force_login(self.user)

    def add_duration(self, seconds):
        return GymSet.objects.create(
            exercise=self.exercise,
            number=self.exercise.sets.count() + 1,
            duration_seconds=seconds,
        )

    def test_duration_editor_has_one_row_and_no_set_target(self):
        response = self.client.get(self.url)

        self.assertEqual(len(response.context["set_rows"]), 1)
        self.assertNotIn(
            "set_type",
            response.context["set_rows"][0]["form"].fields,
        )
        self.assertNotContains(response, "Set planned sets")
        self.assertContains(response, "Save duration")

    def test_duration_can_be_saved_without_a_set_type(self):
        response = self.client.post(self.url, {
            "action": "save",
            "sets-TOTAL_FORMS": "1",
            "sets-INITIAL_FORMS": "1",
            "sets-MIN_NUM_FORMS": "0",
            "sets-MAX_NUM_FORMS": "20",
            "sets-0-minutes": "5",
            "sets-0-seconds": "0",
        })

        self.assertRedirects(response, self.url)
        self.assertEqual(
            self.exercise.sets.get().duration_seconds,
            300,
        )
        self.assertContains(self.client.get(self.url), "5 min recorded")

    def test_workout_counts_activity_without_counting_working_sets(self):
        self.add_duration(300)

        response = self.client.get(
            reverse(
                "tracking:gym-workout-detail",
                args=[self.workout.pk],
            )
        )

        self.assertEqual(response.context["recorded_exercise_count"], 1)
        self.assertEqual(response.context["recorded_set_count"], 0)
        self.assertEqual(response.context["warmup_set_count"], 0)
        self.assertContains(response, "5 min recorded")

    def test_progress_sums_activity_duration_without_counting_sets(self):
        self.add_duration(120)
        self.add_duration(180)

        result = get_training_progress(
            self.user,
            definition=self.definition,
        )

        self.assertEqual(result["summary"]["working_sets"], 0)
        self.assertEqual(result["summary"]["duration_entry_count"], 2)
        self.assertEqual(result["summary"]["duration_seconds"], 300)
        chart = result["exercise_charts"][0]
        self.assertEqual(chart["title"], "Total activity duration")
        self.assertEqual(len(chart["points"]), 1)
        self.assertEqual(chart["points"][0]["value"], 300)

    def test_duration_only_setting_requires_duration_logging(self):
        self.definition.tracking_mode = "strength"

        with self.assertRaises(ValidationError) as error:
            self.definition.full_clean()

        self.assertIn("duration_only", error.exception.message_dict)

    def test_library_setting_also_applies_to_existing_entries(self):
        entry = self.add_duration(300)
        self.definition.duration_only = False
        self.definition.save(update_fields=["duration_only"])

        exercise = GymExercise.objects.get(pk=self.exercise.pk)
        self.assertFalse(exercise.is_duration_only)

        self.definition.duration_only = True
        self.definition.save(update_fields=["duration_only"])

        exercise = GymExercise.objects.get(pk=self.exercise.pk)
        self.assertTrue(exercise.is_duration_only)
        self.assertEqual(exercise.recorded_duration_display, "5 min")
        entry.refresh_from_db()
        self.assertEqual(entry.duration_seconds, 300)

    def test_template_duration_only_activity_does_not_require_set_goal(self):
        from tracking.forms.routines import TemplateExerciseForm
        from tracking.models import WorkoutRoutine, WorkoutTemplate

        routine = WorkoutRoutine.objects.create(
            user=self.user,
            name="Test routine",
            sessions_per_week=3,
        )
        template = WorkoutTemplate.objects.create(
            routine=routine,
            name="Test template",
        )

        form = TemplateExerciseForm(
            data={
                "definition": self.definition.pk,
                "position": 1,
                "target_minutes": 5,
                "target_seconds": 0,
            },
            template=template,
            user=self.user,
        )

        self.assertTrue(form.is_valid(), form.errors)
        entry = form.save()
        self.assertEqual(entry.target_duration_seconds, 300)

        self.definition.duration_only = False
        self.definition.save(update_fields=["duration_only"])

        form = TemplateExerciseForm(
            data={
                "definition": self.definition.pk,
                "position": 1,
                "target_minutes": 5,
                "target_seconds": 0,
            },
            instance=entry,
            template=template,
            user=self.user,
        )

        self.assertFalse(form.is_valid())
        self.assertIn("planned_sets", form.errors)