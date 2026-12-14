from copy import deepcopy
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from tracking.models import GymExercise, GymSet, GymWorkout
from tracking.services.offline_sync import (
    OfflineSyncConflict,
    sync_workout_sets,
    workout_state,
)


class OfflineInclusionTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(
            username="offline-inclusion-owner",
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

    def payload(self, inclusion):
        return {
            "action": "set_inclusion",
            "operation_id": str(uuid4()),
            "account_id": self.owner.pk,
            "exercise_id": self.exercise.pk,
            "base_fingerprint": workout_state(
                self.owner,
                self.workout.pk,
            )["fingerprint"],
            "inclusion": inclusion,
        }

    def test_skip_and_restore(self):
        result = sync_workout_sets(
            self.owner,
            self.payload(GymExercise.Inclusion.SKIPPED),
        )

        self.exercise.refresh_from_db()
        self.assertEqual(
            self.exercise.inclusion,
            GymExercise.Inclusion.SKIPPED,
        )
        self.assertEqual(
            result["exercise_inclusion"],
            GymExercise.Inclusion.SKIPPED,
        )

        sync_workout_sets(
            self.owner,
            self.payload(GymExercise.Inclusion.INCLUDED),
        )

        self.exercise.refresh_from_db()
        self.assertEqual(
            self.exercise.inclusion,
            GymExercise.Inclusion.INCLUDED,
        )

    def test_not_doing_today(self):
        sync_workout_sets(
            self.owner,
            self.payload(GymExercise.Inclusion.OMITTED),
        )

        self.exercise.refresh_from_db()
        self.assertEqual(
            self.exercise.inclusion,
            GymExercise.Inclusion.OMITTED,
        )

    def test_identical_retry_returns_same_receipt(self):
        payload = self.payload(GymExercise.Inclusion.SKIPPED)

        first = sync_workout_sets(self.owner, payload)
        second = sync_workout_sets(self.owner, payload)

        self.assertEqual(first, second)

    def test_operation_cannot_be_reused_for_different_action(self):
        payload = self.payload(GymExercise.Inclusion.SKIPPED)
        sync_workout_sets(self.owner, payload)

        changed = deepcopy(payload)
        changed["inclusion"] = GymExercise.Inclusion.OMITTED

        with self.assertRaises(OfflineSyncConflict):
            sync_workout_sets(self.owner, changed)

    def test_recorded_entries_prevent_skip(self):
        GymSet.objects.create(
            exercise=self.exercise,
            number=1,
            reps=8,
            weight_kg="50.00",
            weight_basis=GymSet.WeightBasis.TOTAL,
        )

        with self.assertRaises(ValidationError):
            sync_workout_sets(
                self.owner,
                self.payload(GymExercise.Inclusion.SKIPPED),
            )

        self.exercise.refresh_from_db()
        self.assertEqual(
            self.exercise.inclusion,
            GymExercise.Inclusion.INCLUDED,
        )
        self.assertEqual(self.exercise.sets.count(), 1)

    def test_completed_workout_prevents_change(self):
        self.workout.status = GymWorkout.Status.COMPLETED
        self.workout.finished_at = timezone.now()
        self.workout.save(update_fields=["status", "finished_at"])

        with self.assertRaises(OfflineSyncConflict):
            sync_workout_sets(
                self.owner,
                self.payload(GymExercise.Inclusion.SKIPPED),
            )