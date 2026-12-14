import json
from copy import deepcopy
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from tracking.models import GymExercise, GymSet, GymWorkout, OfflineOperation
from tracking.services.offline_sync import workout_state


class OfflineSyncTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(username="sync_owner")
        self.other = User.objects.create_user(username="sync_other")

        self.workout = GymWorkout.objects.create(
            user=self.owner,
            title="Offline test",
            date=timezone.localdate(),
            status=GymWorkout.Status.IN_PROGRESS,
            started_at=timezone.now(),
        )
        self.exercise = GymExercise.objects.create(
            workout=self.workout,
            name="Leg press",
            position=1,
        )
        self.url = reverse("tracking:gym-offline-sync")
        self.client.force_login(self.owner)

    def payload(self):
        return {
            "action": "add_sets",
            "operation_id": str(uuid4()),
            "account_id": self.owner.pk,
            "exercise_id": self.exercise.pk,
            "base_fingerprint": workout_state(
                self.owner,
                self.workout.pk,
            )["fingerprint"],
            "sets": [
                {
                    "set_type": "working",
                    "reps": 8,
                    "weight_kg": "50.00",
                    "weight_basis": "total",
                },
            ],
        }

    def post(self, payload):
        return self.client.post(
            self.url,
            json.dumps(payload),
            content_type="application/json",
        )

    def test_identical_retry_does_not_duplicate_sets(self):
        payload = self.payload()

        first = self.post(payload)
        second = self.post(payload)

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json(), second.json())
        self.assertEqual(self.exercise.sets.count(), 1)
        self.assertEqual(OfflineOperation.objects.count(), 1)

    def test_operation_id_cannot_be_reused_with_different_values(self):
        payload = self.payload()
        self.assertEqual(self.post(payload).status_code, 200)

        changed = deepcopy(payload)
        changed["sets"][0]["weight_kg"] = "55.00"

        self.assertEqual(self.post(changed).status_code, 409)
        self.assertEqual(self.exercise.sets.count(), 1)

    def test_server_changes_produce_conflict_without_saving(self):
        payload = self.payload()

        self.exercise.notes = "Changed online."
        self.exercise.save(update_fields=["notes"])

        response = self.post(payload)

        self.assertEqual(response.status_code, 409)
        self.assertFalse(self.exercise.sets.exists())
        self.assertFalse(OfflineOperation.objects.exists())

    def test_invalid_second_row_rolls_back_the_whole_operation(self):
        payload = self.payload()
        payload["sets"].append({
            "set_type": "working",
            "reps": 0,
            "weight_kg": "50.00",
            "weight_basis": "total",
        })

        self.assertEqual(self.post(payload).status_code, 400)
        self.assertFalse(self.exercise.sets.exists())
        self.assertFalse(OfflineOperation.objects.exists())

    def test_other_account_cannot_sync_the_exercise(self):
        payload = self.payload()
        self.client.force_login(self.other)
        payload["account_id"] = self.other.pk

        self.assertEqual(self.post(payload).status_code, 404)
        self.assertFalse(self.exercise.sets.exists())

    def test_completed_workout_rejects_new_offline_entries(self):
        payload = self.payload()
        self.workout.status = GymWorkout.Status.COMPLETED
        self.workout.finished_at = timezone.now()
        self.workout.save(update_fields=["status", "finished_at"])

        self.assertEqual(self.post(payload).status_code, 409)
        self.assertFalse(self.exercise.sets.exists())

    def test_login_and_csrf_are_required(self):
        payload = self.payload()
        self.client.logout()

        self.assertEqual(self.post(payload).status_code, 401)

        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.owner)

        response = protected.post(
            self.url,
            json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(GymSet.objects.exists())