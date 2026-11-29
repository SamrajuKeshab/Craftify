"""Diagnostic management command to verify live Brevo/SMTP email delivery."""
from types import SimpleNamespace

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.notifications.models import Notification
from apps.notifications.services import send_notification_email


class Command(BaseCommand):
    help = "Send a branded Craftify test email to verify Brevo / SMTP configuration."

    def add_arguments(self, parser):
        parser.add_argument(
            "recipient_email",
            type=str,
            help="Destination email address to receive the test email.",
        )

    def handle(self, *args, **options):
        recipient_email = (options["recipient_email"] or "").strip()
        if "@" not in recipient_email:
            raise CommandError("Please provide a valid recipient email address.")

        backend = getattr(settings, "EMAIL_BACKEND", "")
        host = getattr(settings, "EMAIL_HOST", "")
        port = getattr(settings, "EMAIL_PORT", "")
        use_tls = getattr(settings, "EMAIL_USE_TLS", False)
        from_email = getattr(settings, "DEFAULT_FROM_EMAIL", "")
        host_user = getattr(settings, "EMAIL_HOST_USER", "")

        self.stdout.write(f"Email Backend : {backend}")
        self.stdout.write(f"SMTP Server   : {host}:{port} (TLS={use_tls})")
        self.stdout.write(f"SMTP Login    : {host_user or '(not set — using console fallback)'}")
        self.stdout.write(f"From Address  : {from_email}")
        self.stdout.write(f"Recipient     : {recipient_email}")

        if backend.endswith("console.EmailBackend"):
            self.stdout.write(
                self.style.WARNING(
                    "Note: EMAIL_HOST_USER or EMAIL_HOST_PASSWORD is empty (or EMAIL_FORCE_CONSOLE=True), "
                    "so this email will be printed to your terminal instead of sent over SMTP."
                )
            )

        pseudo_recipient = SimpleNamespace(
            id="test-command",
            email=recipient_email,
            full_name="Craftify Admin",
            username="craftify_test",
        )

        try:
            sent = send_notification_email(
                recipient=pseudo_recipient,
                category=Notification.Category.GOVERNANCE,
                title="Craftify SMTP Email Delivery Verified",
                message=(
                    "Your Craftify transactional email configuration is live and working! "
                    "Buyers and artisans will now receive account verification, order confirmation, "
                    "shipping tracking, return, and payout emails directly in their inbox."
                ),
                action_url="/",
                raise_on_error=True,
            )
        except Exception as exc:
            raise CommandError(
                f"SMTP delivery failed: {exc}\n\n"
                "Brevo Checklist:\n"
                "  1. EMAIL_HOST=smtp-relay.brevo.com, EMAIL_PORT=587, EMAIL_USE_TLS=True\n"
                "  2. EMAIL_HOST_USER=<your Brevo SMTP Login from SMTP & API -> SMTP>\n"
                "  3. EMAIL_HOST_PASSWORD=<your generated Brevo SMTP Key (not account password)>\n"
                "  4. DEFAULT_FROM_EMAIL must use an email verified under Brevo -> Senders & IP."
            ) from exc

        if sent:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Test email successfully dispatched to {recipient_email}!"
                )
            )
        else:
            self.stdout.write(
                self.style.WARNING(
                    "Email dispatch skipped (check EMAIL_NOTIFICATIONS_ENABLED=True)."
                )
            )
