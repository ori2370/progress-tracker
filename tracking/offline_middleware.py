import re

from django.utils.cache import patch_cache_control, patch_vary_headers

from .models import GymExercise, GymWorkout


class OfflineWorkoutPageMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        if (
            request.method != "GET"
            or response.status_code != 200
            or not request.user.is_authenticated
            or not response.get("Content-Type", "").startswith("text/html")
        ):
            return response

        workout_match = re.fullmatch(
            r"/gym/workouts/([1-9]\d*)/",
            request.path_info,
        )
        exercise_match = re.fullmatch(
            r"/gym/workout-exercises/([1-9]\d*)/sets/log/",
            request.path_info,
        )

        workout_id = None

        if workout_match:
            workout_id = (
                GymWorkout.objects.filter(
                    pk=int(workout_match.group(1)),
                    user=request.user,
                    status=GymWorkout.Status.IN_PROGRESS,
                )
                .values_list("pk", flat=True)
                .first()
            )
        elif exercise_match:
            workout_id = (
                GymExercise.objects.filter(
                    pk=int(exercise_match.group(1)),
                    workout__user=request.user,
                    workout__status=GymWorkout.Status.IN_PROGRESS,
                )
                .values_list("workout_id", flat=True)
                .first()
            )

        if workout_id is not None:
            response["X-Tracker-Offline-Account"] = str(request.user.pk)
            response["X-Tracker-Offline-Workout"] = str(workout_id)

            patch_cache_control(
                response,
                private=True,
                no_store=True,
            )
            patch_vary_headers(response, ["Cookie"])

        return response