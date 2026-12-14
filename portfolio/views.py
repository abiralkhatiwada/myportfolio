import hashlib
import json
import logging
import secrets
import ipaddress
from django.core.mail import EmailMessage
from collections import defaultdict
from datetime import timedelta
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from .models import (
    BlogPost,
    ContactMessage,
    FlutterApp,
    Profile,
    Project,
    Skill,
)

logger = logging.getLogger(__name__)

TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
MAX_TOKEN_LENGTH = 2048
MAX_VERIFICATION_PARAM_LENGTH = 200
MAX_SUBMISSIONS_PER_HOUR = 3
VERIFICATION_EXPIRY_MINUTES = 20


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def get_client_ip(request):
    forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded_for:
        candidate = forwarded_for.split(",")[0].strip()
    else:
        candidate = request.META.get("REMOTE_ADDR", "").strip()

    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def verify_turnstile(token, request, client_ip):
    """Verify a Cloudflare Turnstile token via the Siteverify API."""
    secret = settings.TURNSTILE_SECRET_KEY
    if not secret or not token or len(token) > MAX_TOKEN_LENGTH:
        return False

    payload = {
        "secret": secret,
        "response": token,
    }
    if client_ip:
        payload["remoteip"] = client_ip

    api_request = Request(
        TURNSTILE_VERIFY_URL,
        data=urlencode(payload).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )

    try:
        with urlopen(api_request, timeout=8) as response:
            result = json.loads(response.read().decode("utf-8"))

        expected_hostname = request.get_host().split(":")[0].lower()
        return (
            result.get("success") is True
            and result.get("action") == "contact"
            and result.get("hostname", "").lower() == expected_hostname
        )
    except (URLError, TimeoutError, ValueError, OSError):
        logger.exception("Turnstile verification failed.")
        return False


# ---------------------------------------------------------------------------
# Home page
# ---------------------------------------------------------------------------

def home(request):
    """Render the portfolio home page."""
    profile = Profile.objects.first()
    skills = Skill.objects.all()
    projects = Project.objects.all()
    recent_posts = BlogPost.objects.filter(is_published=True)[:3]

    grouped_skills = defaultdict(list)
    for skill in skills:
        grouped_skills[skill.category].append(skill)

    context = {
        "profile": profile,
        "grouped_skills": dict(grouped_skills),
        "skills": skills,
        "projects": projects,
        "recent_posts": recent_posts,
        "TURNSTILE_SITE_KEY": settings.TURNSTILE_SITE_KEY,
    }
    return render(request, "pages/home.html", context)


# ---------------------------------------------------------------------------
# Blog
# ---------------------------------------------------------------------------

def blog_list(request):
    """List all published blog posts."""
    context = {
        "profile": Profile.objects.first(),
        "posts": BlogPost.objects.filter(is_published=True),
    }
    return render(request, "pages/blog_list.html", context)


def blog_detail(request, slug):
    """Display a single published blog post."""
    post = get_object_or_404(BlogPost, slug=slug, is_published=True)
    context = {
        "profile": Profile.objects.first(),
        "post": post,
    }
    return render(request, "pages/blog_detail.html", context)


# ---------------------------------------------------------------------------
# Flutter apps
# ---------------------------------------------------------------------------

def app_list(request):
    """List all published Flutter apps."""
    context = {
        "profile": Profile.objects.first(),
        "apps": FlutterApp.objects.filter(is_published=True),
    }
    return render(request, "pages/app_list.html", context)


def app_detail(request, slug):
    """Display a single published Flutter app."""
    app = get_object_or_404(FlutterApp, slug=slug, is_published=True)
    context = {
        "profile": Profile.objects.first(),
        "app": app,
    }
    return render(request, "pages/app_detail.html", context)


# ---------------------------------------------------------------------------
# Contact form & verification
# ---------------------------------------------------------------------------

def contact_submit(request):
    """Validate a contact submission, verify Turnstile, and send verification email."""
    if request.method != "POST":
        return redirect("portfolio:home")

    # Honeypot check: bots often fill hidden fields like `website`.
    if request.POST.get("website", "").strip():
        return redirect("portfolio:home")

    name = request.POST.get("name", "").strip()
    email = request.POST.get("email", "").strip()
    message = request.POST.get("message", "").strip()

    if not name or len(name) > 100:
        messages.error(request, "Please enter a valid name.")
        return redirect("portfolio:home")

    if not email or len(email) > 254:
        messages.error(request, "Please enter a valid email address.")
        return redirect("portfolio:home")

    try:
        validate_email(email)
    except ValidationError:
        messages.error(request, "Please enter a valid email address.")
        return redirect("portfolio:home")

    if not message or len(message) > 5000:
        messages.error(
            request,
            "Your message must be between 1 and 5000 characters.",
        )
        return redirect("portfolio:home")

    client_ip = get_client_ip(request)
    turnstile_token = request.POST.get("cf-turnstile-response", "")

    if not verify_turnstile(turnstile_token, request, client_ip):
        messages.error(request, "Human verification failed. Please try again.")
        return redirect("portfolio:home")

    now = timezone.now()
    # A valid client IP is required for IP-based rate limiting.
    if not client_ip:
        logger.warning("Contact submission rejected: client IP unavailable.")
        messages.error(
            request,
            "We couldn't verify your connection. Please try again later."
        )
        return redirect("home")

    recent_submissions = ContactMessage.objects.filter(
        ip_address=client_ip,
        created_at__gte=now - timedelta(hours=1),
    ).count()

    if recent_submissions >= MAX_SUBMISSIONS_PER_HOUR:
        messages.error(
            request,
            "Too many submissions. Please try again later."
        )
        return redirect("home")

    verification_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(verification_token.encode("utf-8")).hexdigest()

    contact = ContactMessage.objects.create(
        name=name,
        email=email,
        message=message,
        ip_address=client_ip,
        token_hash=token_hash,
        expires_at=now + timedelta(minutes=VERIFICATION_EXPIRY_MINUTES),
    )

    verification_url = (
        f"{request.build_absolute_uri(reverse('portfolio:verify_contact_email'))}"
        f"?{urlencode({'token': verification_token})}"
    )

    subject = "Verify your email - Abiral Khatiwada"
    body = (
        f"Hello {name},\n\n"
        "Thank you for contacting me.\n\n"
        f"Please verify your email address by opening the link below:\n\n"
        f"{verification_url}\n\n"
        f"This link expires in {VERIFICATION_EXPIRY_MINUTES} minutes and can only be used once.\n\n"
        "If you did not submit this message, you can safely ignore this email.\n\n"
        "Regards,\n"
        "Abiral Khatiwada"
    )

    try:
        sent = send_mail(
            subject,
            body,
            settings.EMAIL_HOST_USER,
            [email],
            fail_silently=False,
        )
        if sent != 1:
            raise RuntimeError("Verification email was not sent.")
    except Exception:
        logger.exception("Failed to send contact verification email.")
        contact.delete()
        messages.error(
            request,
            "We couldn't send the verification email. Please try again later.",
        )
        return redirect("portfolio:home")

    messages.success(
        request,
        "Please check your inbox and verify your email address to complete your submission.",
    )
    return redirect("portfolio:home")


def verify_contact_email(request):
    """Verify a visitor's email and deliver their contact message."""
    if request.method not in ("GET", "POST"):
        return redirect("portfolio:home")

    token = (
        request.GET.get("token", "")
        if request.method == "GET"
        else request.POST.get("token", "")
    )
    if not token or len(token) > MAX_VERIFICATION_PARAM_LENGTH:
        messages.error(request, "This verification link is invalid.")
        return redirect("portfolio:home")

    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now = timezone.now()

    contact = ContactMessage.objects.filter(
        token_hash=token_hash,
        expires_at__gt=now,
    ).first()
    if not contact:
        messages.error(
            request,
            "This verification link is invalid or has expired.",
        )
        return redirect("portfolio:home")

    # GET only displays the confirmation page; it does not consume the token.
    if request.method == "GET":
        return render(
            request,
            "pages/verify_contact_email.html",
            {
                "contact": contact,
                "token": token,
            },
        )

    # Claim the notification before contacting SMTP so the transaction ends
    # before network I/O begins.
    stale_after = timezone.now() - timedelta(minutes=10)

    try:
        with transaction.atomic():
            contact = (
                ContactMessage.objects.select_for_update()
                .filter(
                    token_hash=token_hash,
                    expires_at__gt=timezone.now(),
                )
                .first()
            )
            if not contact:
                messages.error(
                    request,
                    "This verification link is invalid or has expired.",
                )
                return redirect("portfolio:home")

            if contact.notification_status == "sent":
                notification_needed = False
            elif (
                contact.notification_status == "sending"
                and contact.notification_attempted_at
                and contact.notification_attempted_at > stale_after
            ):
                messages.info(
                    request,
                    "Your message is currently being processed. Please wait.",
                )
                return redirect("portfolio:home")
            else:
                contact.verified_at = contact.verified_at or timezone.now()
                contact.notification_status = "sending"
                contact.notification_attempted_at = timezone.now()
                contact.save(
                    update_fields=[
                        "verified_at",
                        "notification_status",
                        "notification_attempted_at",
                    ]
                )
                notification_needed = True
    except Exception:
        logger.exception("Failed to prepare contact notification.")
        messages.error(
            request,
            "We couldn't process your verification. Please try again later.",
        )
        return redirect("portfolio:home")

    # Send the owner's notification outside the database transaction.
    if notification_needed:
        try:
            subject = f"New Portfolio Contact from {contact.name}"

            body = (
                f"Name: {contact.name}\n"
                f"Email: {contact.email}\n\n"
                f"Message:\n{contact.message}"
            )

            email = EmailMessage(
                subject=subject,
                body=body,
                from_email=settings.EMAIL_HOST_USER,
                to=[settings.EMAIL_HOST_USER],
                reply_to=[contact.email],
            )

            sent = email.send(fail_silently=False)

            if sent != 1:
                raise RuntimeError("Owner notification was not sent.")

            ContactMessage.objects.filter(pk=contact.pk).update(
                notification_status="sent",
                notification_sent_at=timezone.now(),
                token_hash=None,
            )

        except Exception:
            logger.exception("Failed to send owner contact notification.")

            ContactMessage.objects.filter(pk=contact.pk).update(
                notification_status="failed",
            )

            messages.error(
                request,
                "Your email was verified, but message delivery failed. "
                "Please try the verification link again shortly.",
            )
            return redirect("portfolio:home")


    # Send the visitor's confirmation after owner notification succeeds.
    contact.refresh_from_db()

    if not contact.confirmation_sent_at:
        try:
            sent = send_mail(
                "Your message has been received - Abiral Khatiwada",
                (
                    f"Hello {contact.name},\n\n"
                    "Thank you for contacting me. Your email has been "
                    "verified and your message has been successfully received.\n\n"
                    "I appreciate you reaching out and will get back to you "
                    "if a response is needed.\n\n"
                    "Regards,\n"
                    "Abiral Khatiwada"
                ),
                settings.EMAIL_HOST_USER,
                [contact.email],
                fail_silently=False,
            )
            if sent == 1:
                ContactMessage.objects.filter(pk=contact.pk).update(
                    confirmation_sent_at=timezone.now()
                )
        except Exception:
            logger.exception("Failed to send visitor confirmation email.")

    messages.success(
        request,
        "Your email has been verified and your message has been received. "
        "Thank you!",
    )
    return redirect("portfolio:home")

# ---------------------------------------------------------------------------
# Static / policy endpoints
# ---------------------------------------------------------------------------

def robots_txt(request):
    """Serve robots.txt for search engine crawlers."""
    content = (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /admin/\n\n"
        "Sitemap: https://abiralkhatiwada.com.np/sitemap.xml\n"
    )
    return HttpResponse(content, content_type="text/plain")


def privacy_policy(request):
    """Render the privacy policy page."""
    return render(request, "pages/privacy_policy.html")