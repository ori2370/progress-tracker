from copy import deepcopy
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from tracking.models import GymExercise, GymWorkout
from tracking.services.offline_sync import (
    OfflineSyncConflict,
    sync_workout_sets,
    workout_state,
)


class OfflineSetDeletionTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(
            username="offline-delete-owner",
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
        )

        self.original_save = {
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
                    "reps": reps,
                    "weight_kg": "50.00",
                    "weight_basis": "total",
                    "duration_seconds": None,
                }
                for reps in [8, 7, 6]
            ],
        }
        self.saved = sync_workout_sets(
            self.owner,
            self.original_save,
        )

    def deletion_payload(self):
        return {
            "action": "delete_sets",
            "operation_id": str(uuid4()),
            "account_id": self.owner.pk,
            "exercise_id": self.exercise.pk,
            "base_fingerprint": workout_state(
                self.owner,
                self.workout.pk,
            )["fingerprint"],
            "set_ids": [self.saved["created_sets"][1]["id"]],
        }

    def test_deletion_renumbers_remaining_entries(self):
        result = sync_workout_sets(
            self.owner,
            self.deletion_payload(),
        )

        self.assertEqual(
            list(
                self.exercise.sets.order_by("number").values_list(
                    "number",
                    "reps",
                )
            ),
            [(1, 8), (2, 6)],
        )
        self.assertEqual(
            [entry["number"] for entry in result["remaining_sets"]],
            [1, 2],
        )

    def test_identical_deletion_retry_returns_same_receipt(self):
        payload = self.deletion_payload()

        first = sync_workout_sets(self.owner, payload)
        second = sync_workout_sets(self.owner, payload)

        self.assertEqual(first, second)
        self.assertEqual(self.exercise.sets.count(), 2)

    def test_retrying_original_save_does_not_recreate_deleted_entry(self):
        sync_workout_sets(self.owner, self.deletion_payload())

        result = sync_workout_sets(self.owner, self.original_save)

        self.assertEqual(result, self.saved)
        self.assertEqual(self.exercise.sets.count(), 2)

    def test_server_changes_preserve_entries_and_reject_deletion(self):
        payload = self.deletion_payload()
        self.exercise.notes = "Changed on another device"
        self.exercise.save(update_fields=["notes"])

        with self.assertRaises(OfflineSyncConflict):
            sync_workout_sets(self.owner, payload)

        self.assertEqual(self.exercise.sets.count(), 3)

    def test_missing_target_rolls_back_entire_deletion(self):
        payload = self.deletion_payload()
        payload["set_ids"].append(
            max(entry["id"] for entry in self.saved["created_sets"]) + 1000,
        )

        with self.assertRaises(ValidationError):
            sync_workout_sets(self.owner, payload)

        self.assertEqual(self.exercise.sets.count(), 3)

    def test_deletion_operation_cannot_be_reused_for_another_set(self):
        payload = self.deletion_payload()
        sync_workout_sets(self.owner, payload)

        changed = deepcopy(payload)
        changed["set_ids"] = [self.saved["created_sets"][0]["id"]]

        with self.assertRaises(OfflineSyncConflict):
            sync_workout_sets(self.owner, changed)

        self.assertEqual(self.exercise.sets.count(), 2)