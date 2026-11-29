"""Services for creating in-app Notifications and dispatching transactional SMTP emails."""
import logging

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.utils import timezone
from django.utils.html import escape

from apps.notifications.models import Notification

logger = logging.getLogger(__name__)

_CATEGORY_LABELS = {
    Notification.Category.ORDER: "Order Update",
    Notification.Category.SHIPPING: "Shipping & Delivery",
    Notification.Category.RETURN: "Return & Refund",
    Notification.Category.FINANCE: "Settlement & Payout",
    Notification.Category.REVIEW: "Verified Review",
    Notification.Category.GOVERNANCE: "Craftify Account",
}


def _build_safe_action_link(action_url: str) -> str:
    """Only build deep links for safe internal storefront paths starting with '/'."""
    cleaned = (action_url or "").strip()
    if not cleaned.startswith("/") or cleaned.startswith("//"):
        return ""
    frontend = getattr(settings, "FRONTEND_URL", "http://localhost:3000").rstrip("/")
    return f"{frontend}{cleaned}"


def send_notification_email(
    *,
    recipient,
    category: str,
    title: str,
    message: str,
    action_url: str = "",
    raise_on_error: bool = False,
) -> bool:
    """
    Send a plain-text + HTML-escaped Craftify notification email to `recipient.email`.
    Fails gracefully by default so transient SMTP errors never break checkout or fulfilment.
    """
    if not getattr(settings, "EMAIL_NOTIFICATIONS_ENABLED", True):
        return False

    recipient_email = (getattr(recipient, "email", "") or "").strip()
    if not recipient_email:
        return False

    recipient_name = (
        getattr(recipient, "full_name", "") or getattr(recipient, "username", "") or "there"
    ).strip()
    clean_title = (title or "Craftify Notification").strip()[:160]
    clean_message = (message or "").strip()[:1000]
    category_label = _CATEGORY_LABELS.get(category, "Craftify Update")
    full_link = _build_safe_action_link(action_url)

    subject = f"Craftify — {clean_title}"

    text_lines = [
        f"Hello {recipient_name},",
        "",
        f"[{category_label}] {clean_title}",
        "",
        clean_message,
    ]
    if full_link:
        text_lines.extend(["", f"View in Craftify: {full_link}"])
    text_lines.extend(
        [
            "",
            "— Craftify India · Handmade Art & Craft Marketplace",
        ]
    )
    text_body = "\n".join(text_lines)

    safe_name = escape(recipient_name)
    safe_category = escape(category_label)
    safe_title = escape(clean_title)
    safe_message = escape(clean_message).replace("\n", "<br />")
    action_block = ""
    if full_link:
        safe_link = escape(full_link)
        action_block = (
            f'<p style="margin:24px 0 0 0;">'
            f'<a href="{safe_link}" '
            f'style="display:inline-block;background:#8B4B28;color:#FFFFFF;'
            f'text-decoration:none;font-weight:600;font-size:14px;'
            f'padding:11px 22px;border-radius:8px;">Open in Craftify</a>'
            f"</p>"
        )

    html_body = f"""<!DOCTYPE html>
<html lang="en">
  <body style="margin:0;padding:24px;background:#FAF6F0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#2C2018;">
    <div style="max-width:560px;margin:0 auto;background:#FFFFFF;border:1px solid #EAE1D5;border-radius:12px;overflow:hidden;">
      <div style="background:#171311;padding:18px 24px;">
        <span style="font-family:Georgia,serif;font-size:20px;font-weight:700;color:#FFFFFF;letter-spacing:-0.01em;">Craftify</span>
      </div>
      <div style="padding:28px 24px;">
        <p style="margin:0 0 8px 0;font-size:12px;font-weight:600;color:#8B4B28;text-transform:uppercase;letter-spacing:0.06em;">{safe_category}</p>
        <h1 style="margin:0 0 14px 0;font-family:Georgia,serif;font-size:22px;line-height:1.3;color:#2C2018;">{safe_title}</h1>
        <p style="margin:0 0 12px 0;font-size:14px;line-height:1.6;color:#4F4035;">Hello {safe_name},</p>
        <p style="margin:0;font-size:14px;line-height:1.65;color:#2C2018;">{safe_message}</p>
        {action_block}
      </div>
      <div style="padding:14px 24px;background:#FAF6F0;border-top:1px solid #EAE1D5;font-size:12px;color:#6E5E52;">
        Craftify India · Handmade Art &amp; Craft Marketplace (INR ₹)
      </div>
    </div>
  </body>
</html>"""

    try:
        email = EmailMultiAlternatives(
            subject=subject,
            body=text_body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[recipient_email],
        )
        email.attach_alternative(html_body, "text/html")
        email.send(fail_silently=False)
        logger.info(
            "Dispatched transactional email category=%s to user_id=%s",
            category,
            getattr(recipient, "id", "direct"),
        )
        return True
    except Exception as exc:
        logger.warning(
            "Failed to send transactional email category=%s to %s: %s",
            category,
            recipient_email,
            exc,
        )
        if raise_on_error:
            raise
        return False


def create_notification(
    *,
    recipient,
    category: str,
    title: str,
    message: str,
    action_url: str = "",
    metadata: dict | None = None,
    send_email: bool = True,
) -> Notification | None:
    """
    Persist an in-app notification for a single authenticated user and, once the
    enclosing database transaction commits, dispatch a matching transactional email.
    """
    if recipient is None:
        return None
    clean_title = (title or "").strip()[:160]
    clean_message = (message or "").strip()[:400]
    clean_action_url = (action_url or "").strip()[:255]

    notif = Notification.objects.create(
        recipient=recipient,
        category=category,
        title=clean_title,
        message=clean_message,
        action_url=clean_action_url,
        metadata=metadata or {},
    )

    if send_email and getattr(recipient, "email", ""):
        transaction.on_commit(
            lambda: send_notification_email(
                recipient=recipient,
                category=category,
                title=clean_title,
                message=clean_message,
                action_url=clean_action_url,
            )
        )

    return notif


def mark_notification_read(*, user, notification_id) -> Notification | None:
    """Mark one notification as read strictly if owned by the requesting user."""
    notif = Notification.objects.filter(pk=notification_id, recipient=user).first()
    if notif is None:
        return None
    if not notif.is_read:
        notif.is_read = True
        notif.read_at = timezone.now()
        notif.save(update_fields=["is_read", "read_at", "updated_at"])
    return notif


def mark_all_notifications_read(*, user) -> int:
    """Mark every unread notification for the requesting user as read."""
    return Notification.objects.filter(recipient=user, is_read=False).update(
        is_read=True,
        read_at=timezone.now(),
    )
