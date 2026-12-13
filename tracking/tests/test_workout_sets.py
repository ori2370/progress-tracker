from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from tracking.models import (
    ExerciseTrackingMode,
    GymExercise,
    GymSet,
    GymWorkout,
)


class WorkoutSetsTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(username="sets_owner")
        self.other = User.objects.create_user(username="sets_other")

        self.workout = GymWorkout.objects.create(
            user=self.owner,
            title="Test workout",
            date=timezone.localdate(),
        )
        self.exercise = GymExercise.objects.create(
            workout=self.workout,
            name="Leg press",
            position=1,
            planned_sets=3,
        )
        self.url = reverse(
            "tracking:gym-sets-log",
            args=[self.exercise.pk],
        )
        self.client.force_login(self.owner)

    def payload(self, rows, **extra):
        data = {
            "action": "save",
            "sets-TOTAL_FORMS": str(len(rows)),
            "sets-INITIAL_FORMS": str(len(rows)),
            "sets-MIN_NUM_FORMS": "0",
            "sets-MAX_NUM_FORMS": "20",
        }

        for index, row in enumerate(rows):
            for name, value in row.items():
                data[f"sets-{index}-{name}"] = value

        data.update(extra)
        return data

    def record_strength_sets(self, count):
        for number in range(1, count + 1):
            GymSet.objects.create(
                exercise=self.exercise,
                number=number,
                reps=8,
                weight_kg="50.00",
            )

    def test_only_filled_rows_are_saved(self):
        response = self.client.post(
            self.url,
            self.payload([
                {"reps": "8", "weight_kg": "50.00"},
                {"reps": "7", "weight_kg": "50.00"},
                {},
            ]),
        )

        self.assertRedirects(response, self.url)
        self.assertEqual(
            list(self.exercise.sets.values_list("number", flat=True)),
            [1, 2],
        )

        response = self.client.get(self.url)
        self.assertEqual(len(response.context["set_rows"]), 1)
        self.assertEqual(response.context["set_rows"][0]["number"], 3)

    def test_goal_completion_requires_requesting_an_extra_row(self):
        self.record_strength_sets(3)

        response = self.client.get(self.url)
        self.assertTrue(response.context["goal_reached"])
        self.assertEqual(response.context["set_rows"], [])
        self.assertContains(response, "All 3 planned sets recorded")
        self.assertContains(response, "Add another set")

        response = self.client.get(self.url, {"extra": "1"})
        self.assertEqual(len(response.context["set_rows"]), 1)
        self.assertEqual(response.context["set_rows"][0]["number"], 4)
        self.assertContains(response, "Previous set")
        self.assertContains(response, "data-copy-previous")

        response = self.client.post(
            self.url,
            self.payload(
                [{"reps": "6", "weight_kg": "55.00"}],
                extra="1",
            ),
        )

        self.assertRedirects(response, self.url)
        self.assertEqual(self.exercise.sets.count(), 4)
        self.assertEqual(
            self.client.get(self.url).context["set_rows"],
            [],
        )

    def test_invalid_row_prevents_partial_saving(self):
        response = self.client.post(
            self.url,
            self.payload([
                {"reps": "8", "weight_kg": "50.00"},
                {"reps": "7"},
                {},
            ]),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "weight_kg",
            response.context["formset"].forms[1].errors,
        )
        self.assertEqual(self.exercise.sets.count(), 0)

    def test_empty_submission_does_not_create_sets(self):
        response = self.client.post(
            self.url,
            self.payload([{}, {}, {}]),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Fill at least one set before saving.",
        )
        self.assertEqual(self.exercise.sets.count(), 0)

    def test_duration_rows_and_previous_set_data(self):
        self.exercise.tracking_mode = ExerciseTrackingMode.DURATION
        self.exercise.save(update_fields=["tracking_mode"])

        response = self.client.post(
            self.url,
            self.payload([
                {"minutes": "1", "seconds": "30"},
                {"minutes": "0", "seconds": "45"},
                {},
            ]),
        )

        self.assertRedirects(response, self.url)
        self.assertEqual(
            list(
                self.exercise.sets.values_list(
                    "duration_seconds",
                    flat=True,
                )
            ),
            [90, 45],
        )
        self.assertFalse(
            self.exercise.sets.filter(reps__isnull=False).exists()
        )

        response = self.client.get(self.url)
        self.assertContains(response, 'data-duration="45"')
        self.assertContains(response, "Previous set")
        self.assertContains(response, "data-copy-previous")
        self.assertEqual(len(response.context["set_rows"]), 1)

    def test_plan_is_saved_for_this_exercise(self):
        response = self.client.post(
            self.url,
            {"action": "plan", "planned_sets": "2"},
        )

        self.assertRedirects(response, self.url)
        self.exercise.refresh_from_db()
        self.assertEqual(self.exercise.planned_sets, 2)
        self.assertEqual(self.exercise.sets.count(), 0)
        self.assertEqual(
            len(self.client.get(self.url).context["set_rows"]),
            2,
        )

    def test_other_user_cannot_view_log_or_change_plan(self):
        self.client.force_login(self.other)

        self.assertEqual(
            self.client.get(self.url).status_code,
            404,
        )

        for data in [
            self.payload([
                {"reps": "8", "weight_kg": "50.00"},
                {},
                {},
            ]),
            {"action": "plan", "planned_sets": "1"},
        ]:
            with self.subTest(data=data):
                self.assertEqual(
                    self.client.post(self.url, data).status_code,
                    404,
                )

        self.exercise.refresh_from_db()
        self.assertEqual(self.exercise.planned_sets, 3)
        self.assertEqual(self.exercise.sets.count(), 0)

    def test_bodyweight_display_has_no_basis_label(self):
        for basis in ["", "total", "per_side", "dumbbell"]:
            with self.subTest(basis=basis):
                entry = GymSet(
                    exercise=self.exercise,
                    number=1,
                    reps=23,
                    weight_kg=0,
                    weight_basis=basis,
                )

                self.assertEqual(entry.weight_display, "Bodyweight")
                self.assertEqual(
                    entry.performance_display,
                    "23 reps · Bodyweight",
                )

        response = self.client.post(
            self.url,
            self.payload([
                {"reps": "23", "weight_kg": "0"},
                {},
                {},
            ]),
        )

        self.assertRedirects(response, self.url)
        self.assertEqual(self.exercise.sets.count(), 1)
        self.assertContains(
            self.client.get(self.url),
            "23 reps · Bodyweight",
        )

    def test_empty_rows_inherit_latest_weighted_set_basis(self):
        GymSet.objects.create(
            exercise=self.exercise,
            number=1,
            reps=8,
            weight_kg="40.00",
            weight_basis="per_side",
        )
        GymSet.objects.create(
            exercise=self.exercise,
            number=2,
            reps=12,
            weight_kg="0",
            weight_basis="total",
        )

        response = self.client.get(self.url)
        rows = response.context["set_rows"]

        self.assertEqual(len(rows), 1)
        self.assertEqual(
            rows[0]["form"]["weight_basis"].value(),
            "per_side",
        )
        self.assertIsNone(rows[0]["form"]["reps"].value())
        self.assertIsNone(rows[0]["form"]["weight_kg"].value())

    def test_validation_error_preserves_explicit_basis(self):
        GymSet.objects.create(
            exercise=self.exercise,
            number=1,
            reps=8,
            weight_kg="40.00",
            weight_basis="per_side",
        )

        response = self.client.post(
            self.url,
            self.payload([
                {
                    "reps": "8",
                    "weight_basis": "dumbbell",
                },
                {},
            ]),
        )

        self.assertEqual(response.status_code, 200)
        row_form = response.context["formset"].forms[0]
        self.assertIn("weight_kg", row_form.errors)
        self.assertEqual(
            row_form["weight_basis"].value(),
            "dumbbell",
        )
        self.assertEqual(self.exercise.sets.count(), 1)

    def test_warmup_is_saved_without_reducing_remaining_working_sets(self):
        response = self.client.post(
            self.url,
            self.payload([
                {
                    "set_type": "warmup",
                    "reps": "12",
                    "weight_kg": "20.00",
                },
                {},
                {},
            ]),
        )

        self.assertRedirects(response, self.url)
        entry = self.exercise.sets.get()
        self.assertEqual(entry.set_type, GymSet.SetType.WARMUP)

        response = self.client.get(self.url)
        self.assertEqual(response.context["working_count"], 0)
        self.assertEqual(response.context["warmup_count"], 1)
        self.assertFalse(response.context["goal_reached"])
        self.assertEqual(len(response.context["set_rows"]), 3)

        detail = self.client.get(
            reverse(
                "tracking:gym-workout-detail",
                args=[self.workout.pk],
            )
        )
        self.assertEqual(detail.context["recorded_set_count"], 0)
        self.assertEqual(detail.context["warmup_set_count"], 1)

    def test_changing_only_set_type_does_not_save_an_empty_row(self):
        response = self.client.post(
            self.url,
            self.payload([
                {"set_type": "warmup"},
                {},
                {},
            ]),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Fill at least one set before saving.",
        )
        self.assertFalse(self.exercise.sets.exists())

    def test_editing_a_working_set_to_warmup_reopens_the_goal(self):
        self.record_strength_sets(3)
        entry = self.exercise.sets.first()

        response = self.client.post(
            reverse("tracking:gym-set-update", args=[entry.pk]),
            {
                "set_type": "warmup",
                "reps": "8",
                "weight_kg": "50.00",
                "weight_basis": "total",
            },
        )

        self.assertRedirects(response, self.url)
        entry.refresh_from_db()
        self.assertEqual(entry.set_type, GymSet.SetType.WARMUP)

        response = self.client.get(self.url)
        self.assertEqual(response.context["working_count"], 2)
        self.assertEqual(response.context["warmup_count"], 1)
        self.assertFalse(response.context["goal_reached"])
        self.assertEqual(len(response.context["set_rows"]), 1)

    def test_latest_saved_values_are_separate_for_each_set_type(self):
        for number, set_type, weight in [
            (1, GymSet.SetType.WARMUP, "20.00"),
            (2, GymSet.SetType.WORKING, "50.00"),
            (3, GymSet.SetType.WARMUP, "25.00"),
        ]:
            GymSet.objects.create(
                exercise=self.exercise,
                number=number,
                set_type=set_type,
                reps=8,
                weight_kg=weight,
                weight_basis=GymSet.WeightBasis.TOTAL,
            )

        response = self.client.get(self.url)
        latest = response.context["latest_sets_by_type"]

        self.assertEqual(latest["working"]["weight"], "50.00")
        self.assertEqual(latest["warmup"]["weight"], "25.00")
        self.assertEqual(response.context["working_count"], 1)
        self.assertEqual(len(response.context["set_rows"]), 2)
        self.assertContains(response, 'id="latest-sets-by-type"')

    def test_goal_can_be_reduced_after_logging(self):
        self.record_strength_sets(2)
        before = list(
            self.exercise.sets.values_list(
                "pk", "number", "reps", "weight_kg"
            )
        )

        response = self.client.get(self.url)
        self.assertContains(response, "Update set goal")

        response = self.client.post(
            self.url,
            {"action": "plan", "planned_sets": "2"},
            follow=True,
        )

        self.exercise.refresh_from_db()
        self.assertEqual(self.exercise.planned_sets, 2)
        self.assertTrue(response.context["goal_reached"])
        self.assertEqual(response.context["set_rows"], [])
        self.assertEqual(
            list(
                self.exercise.sets.values_list(
                    "pk", "number", "reps", "weight_kg"
                )
            ),
            before,
        )

    def test_increasing_completed_goal_reopens_remaining_rows(self):
        self.record_strength_sets(3)

        response = self.client.post(
            self.url,
            {"action": "plan", "planned_sets": "5"},
            follow=True,
        )

        self.exercise.refresh_from_db()
        self.assertEqual(self.exercise.planned_sets, 5)
        self.assertEqual(self.exercise.sets.count(), 3)
        self.assertFalse(response.context["goal_reached"])
        self.assertEqual(
            [row["number"] for row in response.context["set_rows"]],
            [4, 5],
        )

    def test_reducing_goal_below_recorded_count_keeps_all_sets(self):
        self.record_strength_sets(3)
        before = list(
            self.exercise.sets.values_list("pk", flat=True)
        )

        response = self.client.post(
            self.url,
            {"action": "plan", "planned_sets": "2"},
            follow=True,
        )

        self.exercise.refresh_from_db()
        self.assertEqual(self.exercise.planned_sets, 2)
        self.assertEqual(response.context["working_count"], 3)
        self.assertTrue(response.context["goal_reached"])
        self.assertEqual(
            list(self.exercise.sets.values_list("pk", flat=True)),
            before,
        )

    def test_invalid_goal_preserves_plan_and_recorded_sets(self):
        self.record_strength_sets(2)

        for value in ("0", "21", "invalid"):
            with self.subTest(value=value):
                response = self.client.post(
                    self.url,
                    {"action": "plan", "planned_sets": value},
                )

                self.assertEqual(response.status_code, 200)
                self.assertIn(
                    "planned_sets",
                    response.context["plan_form"].errors,
                )
                self.assertFalse(response.context["formset"].is_bound)

                self.exercise.refresh_from_db()
                self.assertEqual(self.exercise.planned_sets, 3)
                self.assertEqual(self.exercise.sets.count(), 2)
                self.assertEqual(
                    len(response.context["set_rows"]),
                    1,
                )