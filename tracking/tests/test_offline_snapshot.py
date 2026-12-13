from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from tracking.models import (
    ExerciseDefinition,
    GymExercise,
    GymSet,
    GymWorkout,
    TemplateExercise,
    WorkoutRoutine,
    WorkoutTemplate,
)


class OfflineSnapshotTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(username="offline_owner")
        self.other = User.objects.create_user(username="offline_other")
        self.url = reverse("tracking:gym-offline-snapshot")
        self.client.force_login(self.owner)

        self.definition = ExerciseDefinition.objects.create(
            user=self.owner,
            name="Leg press",
            goal_weight_kg="50.00",
            goal_weight_basis="total",
            goal_reps=8,
        )
        self.routine = WorkoutRoutine.objects.create(
            user=self.owner,
            name="Full body",
        )
        self.template = WorkoutTemplate.objects.create(
            routine=self.routine,
            name="Workout A",
        )
        TemplateExercise.objects.create(
            template=self.template,
            definition=self.definition,
            position=1,
            planned_sets=3,
        )
        self.workout = GymWorkout.objects.create(
            user=self.owner,
            title="Active workout",
            date=timezone.localdate(),
            status=GymWorkout.Status.IN_PROGRESS,
            started_at=timezone.now(),
            source_template=self.template,
        )
        self.exercise = GymExercise.objects.create(
            workout=self.workout,
            definition=self.definition,
            name="Leg press",
            position=1,
            planned_sets=3,
        )
        GymSet.objects.create(
            exercise=self.exercise,
            number=1,
            reps=8,
            weight_kg="50.00",
            weight_basis="total",
            set_type=GymSet.SetType.WARMUP,
        )

    def test_login_is_required_without_redirecting(self):
        self.client.logout()
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            response.json(),
            {"error": "login_required"},
        )

    def test_snapshot_contains_library_templates_and_active_entries(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        data = response.json()

        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["account"]["id"], self.owner.pk)
        self.assertEqual(
            data["definitions"][0]["goal_weight_kg"],
            "50.00",
        )
        self.assertEqual(
            data["routines"][0]["templates"][0]["id"],
            self.template.pk,
        )

        active = data["active_workouts"][0]
        self.assertEqual(active["id"], self.workout.pk)
        self.assertEqual(len(active["fingerprint"]), 64)

        entry = active["exercises"][0]
        self.assertEqual(entry["planned_sets"], 3)
        self.assertEqual(entry["sets"][0]["set_type"], "warmup")
        self.assertEqual(entry["sets"][0]["weight_kg"], "50.00")

    def test_other_accounts_are_not_exported(self):
        ExerciseDefinition.objects.create(
            user=self.other,
            name="PRIVATE_OTHER_EXERCISE",
            notes="PRIVATE_OTHER_NOTES",
        )
        WorkoutRoutine.objects.create(
            user=self.other,
            name="PRIVATE_OTHER_ROUTINE",
        )
        GymWorkout.objects.create(
            user=self.other,
            title="PRIVATE_OTHER_WORKOUT",
            date=timezone.localdate(),
        )

        response = self.client.get(self.url)

        self.assertNotIn("PRIVATE_OTHER_", response.content.decode())

    def test_malformed_cross_account_template_is_not_exported(self):
        foreign = ExerciseDefinition.objects.create(
            user=self.other,
            name="PRIVATE_FOREIGN_EXERCISE",
        )
        TemplateExercise.objects.create(
            template=self.template,
            definition=foreign,
            position=2,
        )

        response = self.client.get(self.url)
        data = response.json()

        self.assertEqual(data["routines"][0]["templates"], [])
        self.assertNotIn(
            "PRIVATE_FOREIGN_EXERCISE",
            response.content.decode(),
        )

    def test_fingerprint_changes_only_when_workout_data_changes(self):
        first = self.client.get(self.url).json()
        second = self.client.get(self.url).json()

        original = first["active_workouts"][0]["fingerprint"]
        self.assertEqual(
            original,
            second["active_workouts"][0]["fingerprint"],
        )

        self.exercise.notes = "Use a different seat setting."
        self.exercise.save(update_fields=["notes"])

        changed = self.client.get(self.url).json()
        self.assertNotEqual(
            original,
            changed["active_workouts"][0]["fingerprint"],
        )

    def test_recent_history_excludes_future_workouts(self):
        previous = GymWorkout.objects.create(
            user=self.owner,
            title="Previous workout",
            date=timezone.localdate() - timedelta(days=1),
        )
        future = GymWorkout.objects.create(
            user=self.owner,
            title="Future workout",
            date=timezone.localdate() + timedelta(days=1),
        )

        data = self.client.get(self.url).json()
        ids = {
            workout["id"]
            for workout in data["recent_workouts"]
        }

        self.assertIn(previous.pk, ids)
        self.assertNotIn(future.pk, ids)
        self.assertNotIn(self.workout.pk, ids)

    def test_snapshot_is_not_http_cached_and_rejects_post(self):
        response = self.client.get(self.url)
        self.assertIn(
            "no-store",
            response.headers["Cache-Control"],
        )
        self.assertIn(
            "private",
            response.headers["Cache-Control"],
        )
        self.assertEqual(
            self.client.post(self.url).status_code,
            405,
        )
    def test_offline_shell_contains_no_account_data(self):
        url = reverse("tracking:gym-offline")
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Offline workouts")
        self.assertNotContains(response, self.owner.username)

        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_session_endpoint_identifies_only_current_account(self):
        url = reverse("tracking:gym-offline-session")
        response = self.client.get(url)

        self.assertEqual(
            response.json(),
            {
                "account": {
                    "id": self.owner.pk,
                    "username": self.owner.username,
                },
            },
        )
        self.assertIn("no-store", response.headers["Cache-Control"])

        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 401)

    def test_worker_has_root_scope_and_no_account_data(self):
        response = self.client.get(reverse("tracking:offline-worker"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Service-Worker-Allowed"], "/")
        self.assertIn("application/javascript", response["Content-Type"])
        self.assertIn("no-store", response["Cache-Control"])
        self.assertNotContains(response, self.owner.username)
    
    def test_session_provides_csrf_token_for_sync(self):
        response = self.client.get(
            reverse("tracking:gym-offline-session"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers.get("X-CSRFToken"))
        self.assertIn("csrftoken", response.cookies)