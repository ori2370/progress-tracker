from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from tracking.models import GymExercise, GymSet, GymWorkout


class GymSetDeletionTests(TestCase):
    def setUp(self):
        users = get_user_model()
        self.owner = users.objects.create_user(
            username="set-delete-owner",
        )
        self.other = users.objects.create_user(
            username="set-delete-other",
        )
        self.workout = GymWorkout.objects.create(
            user=self.owner,
            title="Workout A",
            date=timezone.localdate(),
            status=GymWorkout.Status.IN_PROGRESS,
            started_at=timezone.now(),
        )
        self.exercise = GymExercise.objects.create(
            workout=self.workout,
            name="Leg press",
            position=1,
            planned_sets=3,
        )
        self.entry = GymSet.objects.create(
            exercise=self.exercise,
            number=1,
            reps=8,
            weight_kg=Decimal("50.00"),
            weight_basis=GymSet.WeightBasis.TOTAL,
        )
        self.remaining = GymSet.objects.create(
            exercise=self.exercise,
            number=2,
            reps=7,
            weight_kg=Decimal("50.00"),
            weight_basis=GymSet.WeightBasis.TOTAL,
        )
        self.url = reverse(
            "tracking:gym-set-delete",
            kwargs={"pk": self.entry.pk},
        )
        self.client.force_login(self.owner)

    def test_confirmation_does_not_delete(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            GymSet.objects.filter(pk=self.entry.pk).exists(),
        )

    def test_owner_can_delete_without_changing_other_entries_or_goal(self):
        response = self.client.post(self.url)

        self.assertRedirects(
            response,
            reverse(
                "tracking:gym-sets-log",
                kwargs={"exercise_pk": self.exercise.pk},
            ),
        )
        self.assertFalse(
            GymSet.objects.filter(pk=self.entry.pk).exists(),
        )

        self.remaining.refresh_from_db()
        self.exercise.refresh_from_db()

        self.assertEqual(self.remaining.number, 1)
        self.assertEqual(self.remaining.reps, 7)
        self.assertEqual(self.exercise.planned_sets, 3)
        self.assertEqual(self.exercise.sets.count(), 1)

    def test_other_user_cannot_view_or_delete_entry(self):
        self.client.force_login(self.other)

        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url).status_code, 404)
        self.assertTrue(
            GymSet.objects.filter(pk=self.entry.pk).exists(),
        )

    def test_anonymous_user_cannot_delete(self):
        self.client.logout()

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            GymSet.objects.filter(pk=self.entry.pk).exists(),
        )

    def test_delete_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)

        self.assertEqual(client.post(self.url).status_code, 403)
        self.assertTrue(
            GymSet.objects.filter(pk=self.entry.pk).exists(),
        )

    def test_completed_workout_entry_can_be_deleted(self):
        self.workout.status = GymWorkout.Status.COMPLETED
        self.workout.finished_at = timezone.now()
        self.workout.save(update_fields=["status", "finished_at"])

        self.assertEqual(self.client.post(self.url).status_code, 302)
        self.assertFalse(
            GymSet.objects.filter(pk=self.entry.pk).exists(),
        )

    def test_duration_entry_can_be_deleted(self):
        self.exercise.tracking_mode = "duration"
        self.exercise.save(update_fields=["tracking_mode"])

        entry = GymSet.objects.create(
            exercise=self.exercise,
            number=3,
            duration_seconds=90,
        )
        url = reverse(
            "tracking:gym-set-delete",
            kwargs={"pk": entry.pk},
        )

        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertFalse(GymSet.objects.filter(pk=entry.pk).exists())
    def test_deleting_middle_set_preserves_result_order(self):
        third = GymSet.objects.create(
            exercise=self.exercise,
            number=3,
            reps=6,
            weight_kg=Decimal("45.00"),
            weight_basis=GymSet.WeightBasis.TOTAL,
        )
        url = reverse(
            "tracking:gym-set-delete",
            kwargs={"pk": self.remaining.pk},
        )

        self.assertEqual(self.client.post(url).status_code, 302)

        self.entry.refresh_from_db()
        third.refresh_from_db()

        self.assertEqual(self.entry.number, 1)
        self.assertEqual(third.number, 2)
        self.assertEqual(third.reps, 6)
        self.assertEqual(third.weight_kg, Decimal("45.00"))

    def test_deleting_first_set_renumbers_all_remaining_sets(self):
        third = GymSet.objects.create(
            exercise=self.exercise,
            number=3,
            reps=6,
            weight_kg=Decimal("45.00"),
            weight_basis=GymSet.WeightBasis.TOTAL,
        )

        self.assertEqual(self.client.post(self.url).status_code, 302)

        self.assertEqual(
            list(
                self.exercise.sets.order_by("number").values_list(
                    "pk",
                    "number",
                )
            ),
            [
                (self.remaining.pk, 1),
                (third.pk, 2),
            ],
        )