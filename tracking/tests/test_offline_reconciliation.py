from copy import deepcopy
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from tracking.models import GymExercise, GymSet, GymWorkout
from tracking.services.offline_sync import (
    OfflineSyncConflict,
    sync_workout_sets,
    workout_state,
)


class OfflineReconciliationTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(
            username="reconciliation-owner",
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
        self.other_exercise = GymExercise.objects.create(
            workout=self.workout,
            name="Leg curl",
            position=2,
        )

        state = workout_state(self.owner, self.workout.pk)
        self.expected = next(
            entry
            for entry in state["exercises"]
            if entry["id"] == self.exercise.pk
        )
        self.original = {
            "action": "add_sets",
            "operation_id": str(uuid4()),
            "account_id": self.owner.pk,
            "exercise_id": self.exercise.pk,
            "base_fingerprint": state["fingerprint"],
            "sets": [{
                "set_type": "working",
                "reps": 8,
                "weight_kg": "50.00",
                "weight_basis": "total",
                "duration_seconds": None,
            }],
        }

    def request(self):
        return {
            "action": "reconcile_sets",
            "original": deepcopy(self.original),
            "expected_exercise": deepcopy(self.expected),
        }

    def test_unrelated_skip_does_not_block_save(self):
        self.other_exercise.inclusion = GymExercise.Inclusion.SKIPPED
        self.other_exercise.save(update_fields=["inclusion"])

        result = sync_workout_sets(self.owner, self.request())

        self.assertEqual(self.exercise.sets.count(), 1)

        other = next(
            entry
            for entry in result["workout"]["exercises"]
            if entry["id"] == self.other_exercise.pk
        )
        self.assertEqual(other["inclusion"], GymExercise.Inclusion.SKIPPED)

    def test_original_retry_returns_receipt_without_duplicate(self):
        self.other_exercise.inclusion = GymExercise.Inclusion.OMITTED
        self.other_exercise.save(update_fields=["inclusion"])

        first = sync_workout_sets(self.owner, self.request())
        retry = sync_workout_sets(self.owner, self.original)

        self.assertEqual(first, retry)
        self.assertEqual(self.exercise.sets.count(), 1)

    def test_reconciliation_retry_does_not_duplicate(self):
        payload = self.request()

        first = sync_workout_sets(self.owner, payload)
        second = sync_workout_sets(self.owner, payload)

        self.assertEqual(first, second)
        self.assertEqual(self.exercise.sets.count(), 1)

    def test_target_exercise_change_is_rejected(self):
        self.exercise.notes = "Changed on another device"
        self.exercise.save(update_fields=["notes"])

        with self.assertRaises(OfflineSyncConflict):
            sync_workout_sets(self.owner, self.request())

        self.assertEqual(self.exercise.sets.count(), 0)

    def test_new_server_set_is_not_overwritten(self):
        existing = GymSet.objects.create(
            exercise=self.exercise,
            number=1,
            reps=6,
            weight_kg="45.00",
            weight_basis=GymSet.WeightBasis.TOTAL,
        )

        with self.assertRaises(OfflineSyncConflict):
            sync_workout_sets(self.owner, self.request())

        self.assertEqual(self.exercise.sets.count(), 1)
        existing.refresh_from_db()
        self.assertEqual(existing.reps, 6)

    def test_completed_workout_is_still_rejected(self):
        self.workout.status = GymWorkout.Status.COMPLETED
        self.workout.finished_at = timezone.now()
        self.workout.save(update_fields=["status", "finished_at"])

        with self.assertRaises(OfflineSyncConflict):
            sync_workout_sets(self.owner, self.request())

        self.assertEqual(self.exercise.sets.count(), 0)