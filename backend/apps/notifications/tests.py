"""Tests for transactional notification email dispatch and send_test_email command."""
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings

from apps.notifications.models import Notification
from apps.notifications.services import create_notification, send_notification_email

User = get_user_model()


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    EMAIL_NOTIFICATIONS_ENABLED=True,
    FRONTEND_URL="https://craftify.vercel.app",
    DEFAULT_FROM_EMAIL="Craftify <verified@example.com>",
)
class NotificationEmailDeliveryTests(TestCase):
    def setUp(self):
        self.buyer = User.objects.create_user(
            username="email_buyer",
            email="buyer@example.com",
            password="CraftifyUser#123",
            full_name="Aanya <Craft> Buyer",
            role="BUYER",
        )

    def test_create_notification_dispatches_escaped_html_email_on_commit(self):
        with self.captureOnCommitCallbacks(execute=True):
            notif = create_notification(
                recipient=self.buyer,
                category=Notification.Category.ORDER,
                title="Order CRF-2026-0001 confirmed",
                message="Your handmade pottery order for ₹1,499.00 is confirmed.",
                action_url="/buyer/dashboard",
            )

        self.assertIsNotNone(notif)
        self.assertEqual(len(mail.outbox), 1)
        sent = mail.outbox[0]
        self.assertEqual(sent.to, ["buyer@example.com"])
        self.assertEqual(sent.subject, "Craftify — Order CRF-2026-0001 confirmed")
        self.assertIn("https://craftify.vercel.app/buyer/dashboard", sent.body)

        html_body, mimetype = sent.alternatives[0]
        self.assertEqual(mimetype, "text/html")
        # User full name must be HTML-escaped (no raw <Craft> tag injection)
        self.assertIn("Aanya &lt;Craft&gt; Buyer", html_body)
        self.assertIn("https://craftify.vercel.app/buyer/dashboard", html_body)

    def test_unsafe_external_action_url_is_omitted_from_email(self):
        send_notification_email(
            recipient=self.buyer,
            category=Notification.Category.SHIPPING,
            title="Shipment dispatched",
            message="Courier tracking attached.",
            action_url="https://evil.example.com/phish",
        )

        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn("evil.example.com", mail.outbox[0].body)

    @patch("apps.notifications.services.EmailMultiAlternatives.send", side_effect=OSError("SMTP down"))
    def test_smtp_error_is_caught_safely_by_default(self, _mock_send):
        result = send_notification_email(
            recipient=self.buyer,
            category=Notification.Category.FINANCE,
            title="Payout approved",
            message="₹2,500.00 settled to studio bank account.",
            action_url="/seller/dashboard",
        )
        self.assertFalse(result)

    def test_send_test_email_management_command_succeeds(self):
        out = StringIO()
        call_command("send_test_email", "verify-inbox@example.com", stdout=out)
        output = out.getvalue()
        self.assertIn("Test email successfully dispatched", output)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["verify-inbox@example.com"])
