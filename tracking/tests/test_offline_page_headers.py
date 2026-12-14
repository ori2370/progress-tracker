from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.test import RequestFactory, TestCase
from django.utils import timezone

from tracking.models import GymExercise, GymWorkout
from tracking.offline_middleware import OfflineWorkoutPageMiddleware


class OfflinePageHeaderTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(
            username="offline-page-owner",
        )
        self.other = get_user_model().objects.create_user(
            username="offline-page-other",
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
        self.factory = RequestFactory()

    def response(self, path, user, status=200):
        request = self.factory.get(path)
        request.user = user

        middleware = OfflineWorkoutPageMiddleware(
            lambda request: HttpResponse(
                "<html><body>Workout</body></html>",
                status=status,
            )
        )
        return middleware(request)

    def test_owned_active_workout_is_marked(self):
        response = self.response(
            f"/gym/workouts/{self.workout.pk}/",
            self.owner,
        )

        self.assertEqual(
            response["X-Tracker-Offline-Account"],
            str(self.owner.pk),
        )
        self.assertEqual(
            response["X-Tracker-Offline-Workout"],
            str(self.workout.pk),
        )
        self.assertIn("private", response["Cache-Control"])
        self.assertIn("no-store", response["Cache-Control"])

    def test_owned_exercise_page_is_marked(self):
        response = self.response(
            f"/gym/workout-exercises/{self.exercise.pk}/sets/log/",
            self.owner,
        )

        self.assertEqual(
            response["X-Tracker-Offline-Workout"],
            str(self.workout.pk),
        )

    def test_other_account_is_not_marked(self):
        response = self.response(
            f"/gym/workouts/{self.workout.pk}/",
            self.other,
        )

        self.assertNotIn("X-Tracker-Offline-Account", response)

    def test_anonymous_request_is_not_marked(self):
        response = self.response(
            f"/gym/workouts/{self.workout.pk}/",
            AnonymousUser(),
        )

        self.assertNotIn("X-Tracker-Offline-Account", response)

    def test_completed_workout_is_not_marked(self):
        self.workout.status = GymWorkout.Status.COMPLETED
        self.workout.finished_at = timezone.now()
        self.workout.save(update_fields=["status", "finished_at"])

        response = self.response(
            f"/gym/workouts/{self.workout.pk}/",
            self.owner,
        )

        self.assertNotIn("X-Tracker-Offline-Account", response)

    def test_error_response_is_not_marked(self):
        response = self.response(
            f"/gym/workouts/{self.workout.pk}/",
            self.owner,
            status=404,
        )

        self.assertNotIn("X-Tracker-Offline-Account", response)