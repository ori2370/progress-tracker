import os
import re

from django.utils import timezone
from django.utils.dateparse import parse_datetime


def get_build_version():
    revision = os.environ.get(
        "APP_BUILD_REVISION",
        "development",
    ).strip()

    if not re.fullmatch(r"[0-9a-fA-F]{40}", revision):
        return {
            "revision": "development",
            "short_revision": "development",
            "built_at": None,
        }

    timestamp = os.environ.get("APP_BUILD_TIME", "").strip()

    try:
        built_at = parse_datetime(timestamp) if timestamp else None
    except ValueError:
        built_at = None

    if built_at is not None and timezone.is_naive(built_at):
        built_at = None

    return {
        "revision": revision,
        "short_revision": revision[:7],
        "built_at": built_at,
    }