from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from tracking.models import TennisFocus, TennisSession


class SessionFocusTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(username="session_focus_owner")
        self.other = User.objects.create_user(username="session_focus_other")
        self.today = timezone.localdate()

        self.focus = TennisFocus.objects.create(
            user=self.owner,
            title="Backhand consistency",
            start_date=self.today,
        )
        self.session = TennisSession.objects.create(
            user=self.owner,
            date=self.today,
            session_type="practice",
            focus="Practice",
            notes="Keep these notes.",
        )
        self.url = reverse(
            "tracking:tennis-session-focus",
            args=[self.session.pk],
        )
        self.client.force_login(self.owner)

    def new_focus_data(self):
        return {
            "new_focus": "1",
            "training_focus": "",
            "new-focus-title": "Serve placement",
            "new-focus-goal": "Aim for the corners.",
            "new-focus-start_date": self.today.isoformat(),
            "new-focus-end_date": "",
            "new-focus-target_sessions": "4",
        }

    def test_owner_can_attach_and_remove_focus_without_changing_session(self):
        response = self.client.post(
            self.url,
            {"training_focus": self.focus.pk},
        )
        self.assertRedirects(
            response,
            reverse("tracking:tennis-list"),
        )

        self.session.refresh_from_db()
        self.assertEqual(self.session.training_focus, self.focus)
        self.assertEqual(self.session.notes, "Keep these notes.")
        self.assertEqual(self.session.date, self.today)
        self.assertEqual(
            self.session.status,
            TennisSession.Status.COMPLETED,
        )

        response = self.client.post(
            self.url,
            {"training_focus": ""},
        )
        self.assertEqual(response.status_code, 302)
        self.session.refresh_from_db()
        self.assertIsNone(self.session.training_focus)

    def test_new_focus_is_created_and_attached_to_existing_session(self):
        response = self.client.post(self.url, self.new_focus_data())

        self.assertRedirects(
            response,
            reverse("tracking:tennis-list"),
        )
        self.session.refresh_from_db()
        focus = self.session.training_focus

        self.assertEqual(focus.title, "Serve placement")
        self.assertEqual(focus.user, self.owner)
        self.assertIsNone(focus.end_date)
        self.assertEqual(focus.target_sessions, 4)

    def test_invalid_new_focus_does_not_create_or_attach_anything(self):
        data = self.new_focus_data()
        data["new-focus-title"] = ""

        response = self.client.post(self.url, data)

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "title",
            response.context["new_focus_form"].errors,
        )
        self.assertEqual(TennisFocus.objects.count(), 1)
        self.session.refresh_from_db()
        self.assertIsNone(self.session.training_focus)

    def test_cannot_select_existing_focus_and_create_another_together(self):
        data = self.new_focus_data()
        data["training_focus"] = self.focus.pk

        response = self.client.post(self.url, data)

        self.assertEqual(response.status_code, 200)
        self.assertIn("training_focus", response.context["form"].errors)
        self.assertEqual(TennisFocus.objects.count(), 1)
        self.session.refresh_from_db()
        self.assertIsNone(self.session.training_focus)

    def test_another_users_focus_is_rejected(self):
        private_focus = TennisFocus.objects.create(
            user=self.other,
            title="Private goal",
            start_date=self.today,
        )

        response = self.client.post(
            self.url,
            {"training_focus": private_focus.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("training_focus", response.context["form"].errors)
        self.session.refresh_from_db()
        self.assertIsNone(self.session.training_focus)

    def test_another_user_cannot_view_or_update_session_focus(self):
        self.client.force_login(self.other)

        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(
            self.client.post(self.url, self.new_focus_data()).status_code,
            404,
        )
        self.assertEqual(TennisFocus.objects.count(), 1)

    def test_session_creation_can_create_and_attach_focus(self):
        data = self.new_focus_data()
        data.update({
            "recording_mode": "completed",
            "date": self.today.isoformat(),
            "session_type": "practice",
            "focus": "Serve practice",
            "set_count": "0",
            "sets-TOTAL_FORMS": "5",
            "sets-INITIAL_FORMS": "0",
            "sets-MIN_NUM_FORMS": "0",
            "sets-MAX_NUM_FORMS": "5",
        })

        response = self.client.post(
            reverse("tracking:tennis-create"),
            data,
        )

        self.assertRedirects(
            response,
            reverse("tracking:tennis-list"),
        )
        session = TennisSession.objects.get(focus="Serve practice")
        self.assertEqual(session.training_focus.title, "Serve placement")
        self.assertEqual(session.training_focus.user, self.owner)

    def test_invalid_session_does_not_leave_a_new_focus_behind(self):
        data = self.new_focus_data()
        data.update({
            "recording_mode": "completed",
            "date": self.today.isoformat(),
            "session_type": "practice",
            "focus": "",
            "set_count": "0",
            "sets-TOTAL_FORMS": "5",
            "sets-INITIAL_FORMS": "0",
            "sets-MIN_NUM_FORMS": "0",
            "sets-MAX_NUM_FORMS": "5",
        })

        response = self.client.post(
            reverse("tracking:tennis-create"),
            data,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(TennisFocus.objects.count(), 1)
        self.assertEqual(TennisSession.objects.count(), 1)