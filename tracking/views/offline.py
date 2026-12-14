from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache
from django.http import HttpResponse
from django.template.loader import render_to_string
from django.views.generic import TemplateView
from ..services.offline_snapshot import build_offline_snapshot
import json
from django.middleware.csrf import get_token
from django.core.exceptions import ValidationError
from django.http import Http404

from ..services.offline_sync import (
    OfflineSyncConflict,
    sync_workout_sets,
)

@method_decorator(never_cache, name="dispatch")
class OfflineSnapshotView(View):
    def get(self, request):
        if not request.user.is_authenticated:
            return JsonResponse(
                {"error": "login_required"},
                status=401,
            )

        return JsonResponse(build_offline_snapshot(request.user))


class OfflineWorkoutPageView(TemplateView):
    template_name = "tracking/offline_workouts.html"


@method_decorator(never_cache, name="dispatch")
class OfflineSessionView(View):
    def get(self, request):
        if not request.user.is_authenticated:
            return JsonResponse(
                {"error": "login_required"},
                status=401,
            )

        response = JsonResponse({
            "account": {
                "id": request.user.pk,
                "username": request.user.get_username(),
            },
        })
        response["X-CSRFToken"] = get_token(request)
        return response


@method_decorator(never_cache, name="dispatch")
class OfflineWorkerView(View):
    def get(self, request):
        response = HttpResponse(
            render_to_string("tracking/offline_worker.js"),
            content_type="application/javascript",
        )
        response["Service-Worker-Allowed"] = "/"
        return response

@method_decorator(never_cache, name="dispatch")
class OfflineSyncView(View):
    def post(self, request):
        if not request.user.is_authenticated:
            return JsonResponse(
                {"error": "login_required"},
                status=401,
            )

        if request.content_type != "application/json":
            return JsonResponse(
                {"error": "json_required"},
                status=400,
            )

        if len(request.body) > 128 * 1024:
            return JsonResponse(
                {"error": "request_too_large"},
                status=413,
            )

        try:
            payload = json.loads(request.body)
            result = sync_workout_sets(request.user, payload)
        except (ValueError, UnicodeDecodeError):
            return JsonResponse(
                {"error": "invalid_json"},
                status=400,
            )
        except Http404:
            return JsonResponse(
                {"error": "not_found"},
                status=404,
            )
        except OfflineSyncConflict as error:
            return JsonResponse(
                {
                    "error": "conflict",
                    "message": str(error),
                },
                status=409,
            )
        except ValidationError as error:
            return JsonResponse(
                {
                    "error": "validation_failed",
                    "details": (
                        error.message_dict
                        if hasattr(error, "message_dict")
                        else error.messages
                    ),
                },
                status=400,
            )

        return JsonResponse(result)
