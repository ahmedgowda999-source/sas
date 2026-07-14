"""
Management command: probe candidate SAS4 endpoints safely (GET-only,
read-only requests) to help discover the endpoints still marked as
unconfirmed in SAS4_API_Documentation (sections 4, 6, 7, 11, 12).

Why this exists: I can't reach 41.33.60.43 from my sandbox (it's inside your
network / not on my allowlist), so I can't test these myself. This script
runs from YOUR machine (where the server is reachable) and tries a curated
list of GET requests only - no guessed write/mutating endpoints (like
change-profile) are attempted here, since a wrong guess on a POST/PUT/PATCH
against production could actually change a real customer's account. Those
still need manual Network-tab capture from the SAS4 admin panel.

Confirmed so far (2026-07-10 run):
    - GET /admin/api/index.php/api/user/{id}  -> 200, full user detail
    - POST index/profile (existing encrypted method) -> 200, real profile list

Usage:
    python manage.py sas4_probe
    python manage.py sas4_probe --user-id 1279 --phone 01003514790 --full

    --user-id  a user id to test per-user detail/search endpoints against
    --phone    a real phone number (any format) to test phone-filter guesses
               against index/user and user/, to see if a direct search filter
               exists (would let us drop the full pagination scan on login)
    --full     print the complete JSON body (not a 200-char snippet) for the
               single-user endpoint and index/profile, so we can check for
               quota/usage fields (remaining_traffic, used_traffic, ...)

After running, copy the full terminal output and send it back so we can see
what's actually there.
"""

import json

import requests
from django.conf import settings
from django.core.management.base import BaseCommand

from portal.sas4 import crypto
from portal.sas4.client import SAS4APIError, SAS4AuthError, sas4_client

# مفاتيح لازم تتخفي لو ظهرت في أي رد JSON قبل ما تتطبع على الترمينال - أهم
# مثال حقيقي: user/overview بيرجع حقل "password" (باسورد العميل الحقيقي
# بالنص الواضح) - السكريبت ده بيتشغل يدوي من جهاز المطور وبيتنسخ ناتجه
# ويتبعت لأي حد للمراجعة، فمينفعش يسيب باسوردات حقيقية تتطبع من غير قصد.
_SENSITIVE_JSON_KEYS = {"password", "pass", "secret", "aes_key", "token", "authorization"}


def _redact_sensitive(value):
    """بترجع نسخة من value (dict/list/غيره) بعد إخفاء أي قيمة لمفتاح حساس."""
    if isinstance(value, dict):
        redacted = {}
        for key, sub_value in value.items():
            if isinstance(key, str) and key.lower() in _SENSITIVE_JSON_KEYS:
                redacted[key] = "***REDACTED***"
            else:
                redacted[key] = _redact_sensitive(sub_value)
        return redacted
    if isinstance(value, list):
        return [_redact_sensitive(item) for item in value]
    return value


class Command(BaseCommand):
    help = "Probe candidate SAS4 endpoints (GET/read-only) to help discover undocumented endpoints."

    def add_arguments(self, parser):
        parser.add_argument("--user-id", type=int, default=None, help="A user id to test detail/search endpoints against.")
        parser.add_argument("--phone", type=str, default=None, help="A real phone number to test phone-filter guesses against.")
        parser.add_argument("--full", action="store_true", help="Print full JSON bodies instead of 200-char snippets.")

    def handle(self, *args, **options):
        user_id = options.get("user_id")
        phone = options.get("phone")
        full = options.get("full")

        self.stdout.write("Logging in as manager...")
        try:
            token = sas4_client.login(force=True)
        except (SAS4APIError, SAS4AuthError) as exc:
            self.stderr.write(f"Login failed: {exc}")
            return
        self.stdout.write(self.style.SUCCESS("Login OK, token acquired.\n"))

        base = settings.SAS4_BASE_URL.rstrip("/")
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

        admin_base = "/admin/api/index.php/api"
        user_base = "/user/api/index.php/api"

        # (path, params, "dump_full" flag)
        candidates = [
            (f"{admin_base}/index/invoice", None, False),
            (f"{admin_base}/index/transaction", None, False),
            (f"{admin_base}/index/extension", None, False),
        ]

        if user_id:
            candidates += [
                (f"{admin_base}/user/{user_id}", None, True),  # confirmed 200 - dump full this time
                (f"{admin_base}/user/{user_id}/overview", None, False),
                (f"{admin_base}/user/{user_id}/service", None, False),
                (f"{admin_base}/user/{user_id}/data", None, False),
            ]
        else:
            self.stdout.write(self.style.WARNING("No --user-id given, skipping per-user detail probes.\n"))

        if phone:
            # Guessing at a direct phone-filter/search endpoint - if any of
            # these work, we could stop scanning all pages on every login.
            candidates += [
                (f"{admin_base}/user", {"phone": phone}, False),
                (f"{admin_base}/index/user", {"phone": phone}, False),
                (f"{admin_base}/user/search", {"phone": phone}, False),
                (f"{admin_base}/user/find", {"phone": phone}, False),
                (f"{admin_base}/user/phone/{phone}", None, False),
            ]
        else:
            self.stdout.write(self.style.WARNING("No --phone given, skipping phone-filter search probes.\n"))

        # Probed with the *manager* token just to confirm they need a
        # different (customer) JWT, per doc section 12.
        candidates += [
            (f"{user_base}/dashboard", None, False),
            (f"{user_base}/user", None, False),
            (f"{user_base}/service", None, False),
            (f"{user_base}/packages", None, False),
            (f"{user_base}/resources/gateways", None, False),
            (f"{user_base}/resources/menu", None, False),
        ]

        self.stdout.write(f"Testing {len(candidates)} candidate endpoints (all GET / read-only)...\n")
        self.stdout.write("=" * 78)

        for path, params, dump_full in candidates:
            url = f"{base}{path}"
            try:
                resp = requests.get(url, headers=headers, params=params, timeout=15)
                qs = f"?{requests.compat.urlencode(params)}" if params else ""
                line = f"[{resp.status_code}] GET {path}{qs}"
                if resp.status_code == 200:
                    self.stdout.write(self.style.SUCCESS(line))
                else:
                    self.stdout.write(line)

                if resp.status_code == 200 and (full or dump_full):
                    try:
                        pretty = json.dumps(_redact_sensitive(resp.json()), ensure_ascii=False, indent=2)
                    except ValueError:
                        pretty = resp.text
                    self.stdout.write(pretty)
                else:
                    self.stdout.write(f"    -> {resp.text[:200].replace(chr(10), ' ')}")
            except requests.RequestException as exc:
                self.stdout.write(self.style.ERROR(f"[ERR] GET {path} -> {exc}"))
            self.stdout.write("-" * 78)

        # For comparison / full dump: the documented POST+encrypted form of
        # index/profile (already confirmed working - just useful to see the
        # full field list once, e.g. to understand `type` values).
        self.stdout.write("\nindex/profile via POST+encrypted (confirmed working method):")
        try:
            payload = crypto.encrypt("{}", settings.SAS4_AES_KEY)
            resp = requests.post(
                f"{base}{admin_base}/index/profile",
                headers=headers,
                data={"payload": payload},
                timeout=15,
            )
            self.stdout.write(f"[{resp.status_code}] POST {admin_base}/index/profile")
            if resp.status_code == 200 and full:
                self.stdout.write(json.dumps(_redact_sensitive(resp.json()), ensure_ascii=False, indent=2))
            else:
                self.stdout.write(f"    -> {resp.text[:300]}")
        except requests.RequestException as exc:
            self.stdout.write(self.style.ERROR(f"[ERR] {exc}"))

        self.stdout.write("\nDone. Copy this whole output and send it back for analysis.")
        self.stdout.write(
            "Note: only safe GET requests were tried here. Change-profile and any other "
            "write action still needs manual Network-tab capture from the SAS4 admin panel "
            "(see doc section 8 / 11.5.1) - guessing a mutating endpoint against production "
            "is too risky to automate."
        )
