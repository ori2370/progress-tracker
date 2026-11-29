import os
from datetime import datetime, timezone as datetime_timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from tracking.services.build_version import get_build_version


class BuildVersionTests(TestCase):
    def test_development_without_build_metadata(self):
        with patch.dict(os.environ, {}, clear=True):
            version = get_build_version()

        self.assertEqual(version["short_revision"], "development")
        self.assertIsNone(version["built_at"])

    def test_valid_revision_and_timestamp(self):
        revision = "a" * 40

        with patch.dict(
            os.environ,
            {
                "APP_BUILD_REVISION": revision,
                "APP_BUILD_TIME": "2026-11-29T12:30:00Z",
            },
        ):
            version = get_build_version()

        self.assertEqual(version["revision"], revision)
        self.assertEqual(version["short_revision"], "aaaaaaa")
        self.assertEqual(
            version["built_at"],
            datetime(
                2026, 11, 29, 12, 30,
                tzinfo=datetime_timezone.utc,
            ),
        )

    def test_invalid_metadata_is_handled(self):
        for timestamp in [
            "invalid",
            "2026-99-99T12:30:00Z",
            "2026-11-29T12:30:00",
        ]:
            with self.subTest(timestamp=timestamp):
                with patch.dict(
                    os.environ,
                    {
                        "APP_BUILD_REVISION": "b" * 40,
                        "APP_BUILD_TIME": timestamp,
                    },
                ):
                    version = get_build_version()

                self.assertEqual(version["short_revision"], "bbbbbbb")
                self.assertIsNone(version["built_at"])

        with patch.dict(
            os.environ,
            {"APP_BUILD_REVISION": "invalid"},
        ):
            self.assertEqual(
                get_build_version()["short_revision"],
                "development",
            )

    def test_version_appears_only_on_profile(self):
        user = get_user_model().objects.create_user(
            username="version_owner",
        )
        self.client.force_login(user)

        with patch.dict(
            os.environ,
            {
                "APP_BUILD_REVISION": "c" * 40,
                "APP_BUILD_TIME": "2026-11-29T12:30:00Z",
            },
        ):
            response = self.client.get(reverse("tracking:profile"))
            self.assertContains(response, "ccccccc")
            self.assertContains(response, "profile-build-version")

            response = self.client.get(
                reverse("tracking:password-change")
            )
            self.assertNotContains(response, "profile-build-version")