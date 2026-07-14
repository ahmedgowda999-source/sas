"""
عميل (Client) للتواصل مع سيرفر SAS4 مباشرة، بدل ما نعدي على SAS PAY كوسيط.
مبني على توثيق SAS4_API_Documentation.md + التقاطات Network حقيقية.

⚠️ مبدأ أساسي في الملف ده (2026-07-12): فيه نظامين منفصلين تماماً على نفس
السيرفر، ومهم نميز بينهم بوضوح في الكود:

    1) Admin API  (/admin/api/index.php/api/...)
       بتوكن حساب المدير (SAS4_MANAGER_USERNAME/PASSWORD) - للعمليات
       الإدارية بس: البحث عن عميل، بياناته، تفعيل الباقة الحالية، قايمة
       الباقات العامة. الميثودز هنا كلها من غير `_customer` في الاسم.

    2) User API   (/user/api/index.php/api/...)
       بتوكن العميل نفسه (JWT من login_customer، مش توكن المدير) - أي حاجة
       بتخص العميل تحديداً لازم تعدي من هنا لو موجود endpoint حقيقي مؤكد
       ليها (مش تخمين). الميثودز هنا كلها لاحقة `_customer` في الاسم.

حالة الـ endpoints المؤكدة فعلياً (مش تخمين - كلها من التقاط Network حقيقي):
    Admin API:
        - login                            -> ✅ مؤكد
        - get_users (index/user)           -> ✅ مؤكد
        - get_user_detail (GET user/{id})  -> ✅ مؤكد (2026-07-10)
        - get_user_overview (user/overview/{id}) -> ✅ مؤكد (2026-07-11)
        - activate_package (user/activate) -> ✅ مؤكد
        - list_profiles (index/profile)    -> ✅ مؤكد (POST + payload مشفر)
        - change_profile                   -> ❌ لسه مش مكتشف
    User API (لازم customer token من login_customer):
        - login_customer (auth/login)                -> ✅ مؤكد (2026-07-11)
        - get_customer_dashboard/service/user         -> ✅ مؤكد (2026-07-11)
        - get_customer_extensions (extensions)        -> ✅ مؤكد (2026-07-12)
        - extend_package_customer (user/extend)       -> ✅ مؤكد (2026-07-12)
          اكتُشف بالتقاط Network حقيقي من واجهة العميل نفسها على سيرفر
          مرجعي (192.168.210.210 - استُخدم للمراقبة بس، مش سيرفر التطوير).
          الـ payload الصحيح: {"profile_id": "<id>", "current_password": true}
          - مفيش user_id ولا extension_id خالص. أهم اكتشاف: الـ endpoint
          الصح لتمديد/إضافة باقة هو على User API مش Admin API، واللي كنا
          بنستخدمه قبل كده على Admin API (بتوكن مدير + user_id/extension_id)
          كان تخمين غلط بيرجع رد فاضي (200 لكن من غير أي body).

كل الكود والاختبارات موجهة لسيرفر التطوير 192.168.211.211 (SAS4_BASE_URL) -
ده اللي لازم يفضل ثابت لحد ما التجارب كلها تخلص، مش أي سيرفر تاني.
"""

import json
import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from django.conf import settings
from django.core.cache import cache

from . import crypto
from .known_data import ESTIMATED_TAX_PERCENT, KNOWN_EXTENSIONS_BY_PROFILE, KNOWN_PROFILES

logger = logging.getLogger("portal.sas4")

TOKEN_CACHE_KEY = "sas4:manager_token"
TOKEN_CACHE_TIMEOUT = 6 * 24 * 60 * 60  # 6 أيام (التوكن صالح ~أسبوع حسب التوثيق)
# كانت 60 ثانية بس (زي ما التوثيق اقترح) - رفعناها لـ 10 دقايق عشان محاولات
# الدخول المتقاربة متعملش full scan تاني كل مرة. بيانات العميل (رصيد/باقة)
# لسه بتتجاب live وقت الدخول الفعلي - الكاش ده بس لصفحات البحث برقم الهاتف.
USERS_PAGE_CACHE_TIMEOUT = 600
MAX_USER_PAGES = 300  # حماية من infinite loop لو last_page/total مش موثوقين
MAX_SCAN_SECONDS = 45  # حد أقصى زمني للبحث الكامل عشان الطلب مايفضلش عالق
CONCURRENT_PAGE_WORKERS = 10  # عدد الصفحات اللي بتتجاب بالتوازي بدل واحدة واحدة

PROFILES_CACHE_KEY = "sas4:all_profiles"
PROFILES_CACHE_TIMEOUT = 300  # الباقات نادراً ما بتتغير - 5 دقايق كافية
MAX_PROFILE_PAGES = 50  # حماية من infinite loop زي MAX_USER_PAGES


class SAS4APIError(Exception):
    """خطأ عام في التواصل مع SAS4 API."""


class SAS4AuthError(SAS4APIError):
    """فشل تسجيل الدخول أو انتهت صلاحية التوكن."""


class SAS4UserNotFoundError(SAS4APIError):
    """لم يتم إيجاد مستخدم بالبيانات المعطاة."""


class SAS4Client:
    """
    Wrapper حول SAS4 Admin API. بيستخدم حساب Manager واحد (من الـ settings)
    نيابة عن كل العملاء (لأن تسجيل دخول العميل عندنا برقم الهاتف بس، من غير
    باسورد شخصي - زي ما موضح في التوثيق قسم 1).
    """

    def __init__(self):
        self.base_url = settings.SAS4_BASE_URL.rstrip("/")
        self.aes_key = settings.SAS4_AES_KEY
        self.username = settings.SAS4_MANAGER_USERNAME
        self.password = settings.SAS4_MANAGER_PASSWORD
        self.timeout = getattr(settings, "SAS4_REQUEST_TIMEOUT", 15)

    def __repr__(self):
        """
        Hardening: بدون override زي ده، أي مكان بيطبع/بيسجل الـ instance ده
        (self) - أو أي أداة زي Django DEBUG error page بتعرض قيم متغيرات -
        ممكن تعتمد على الـ repr الافتراضي اللي بيدي غالباً اسم الكلاس بس،
        لكن أي تعديل مستقبلي (أو مكتبة debugging) ممكن تحاول تعرض __dict__
        كامل. الـ override ده بيضمن إن password/aes_key/username ميظهروش
        خالص حتى لو حصل كده - بيوري base_url بس (مش حساس).
        """
        return f"<SAS4Client base_url={self.base_url!r}>"

    __str__ = __repr__

    # ------------------------------------------------------------------
    # أدوات مساعدة عامة
    # ------------------------------------------------------------------
    def _encrypt(self, data: dict) -> str:
        return crypto.encrypt(json.dumps(data, ensure_ascii=False), self.aes_key)

    def _url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    # ------------------------------------------------------------------
    # 2.1 / 3.1 - تسجيل دخول المدير + كاش التوكن
    # ------------------------------------------------------------------
    def login(self, force: bool = False) -> str:
        """يرجع توكن المدير (من الكاش لو موجود وصالح، وإلا بيسجل دخول جديد)."""
        if not force:
            cached = cache.get(TOKEN_CACHE_KEY)
            if cached:
                return cached

        if not self.username or not self.password:
            raise SAS4AuthError(
                "بيانات دخول المدير (SAS4_MANAGER_USERNAME / SAS4_MANAGER_PASSWORD) "
                "لسه مش متظبطة في متغيرات البيئة."
            )

        payload = self._encrypt({"username": self.username, "password": self.password})
        try:
            resp = requests.post(
                self._url("/admin/api/index.php/api/login"),
                data={"payload": payload},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise SAS4APIError(f"تعذر الاتصال بسيرفر SAS4: {exc}") from exc

        if resp.status_code != 200:
            raise SAS4AuthError(f"فشل تسجيل دخول المدير (HTTP {resp.status_code}): {resp.text[:300]}")

        try:
            body = resp.json()
        except ValueError as exc:
            raise SAS4AuthError(f"رد غير متوقع (مش JSON) من endpoint الدخول: {resp.text[:300]}") from exc

        token = body.get("token")
        if not token:
            raise SAS4AuthError(f"مفيش token في رد تسجيل الدخول: {body}")

        cache.set(TOKEN_CACHE_KEY, token, TOKEN_CACHE_TIMEOUT)
        return token

    def _auth_headers(self) -> dict:
        return {"Authorization": f"Bearer {self.login()}"}

    def _request(self, method: str, path: str, *, retry_on_401: bool = True, **kwargs) -> requests.Response:
        headers = kwargs.pop("headers", {})
        headers.update(self._auth_headers())
        try:
            resp = requests.request(method, self._url(path), headers=headers, timeout=self.timeout, **kwargs)
        except requests.RequestException as exc:
            raise SAS4APIError(f"تعذر الاتصال بسيرفر SAS4 ({path}): {exc}") from exc

        if resp.status_code == 401 and retry_on_401:
            logger.info("SAS4 token expired, logging in again...")
            self.login(force=True)
            return self._request(method, path, retry_on_401=False, **kwargs)

        return resp

    # ------------------------------------------------------------------
    # 3.2 - قائمة المستخدمين + البحث برقم الهاتف / الـ id
    # ------------------------------------------------------------------
    def get_users_page(self, page: int = 1, *, use_cache: bool = True) -> list:
        cache_key = f"sas4:users_page:{page}"
        if use_cache:
            cached = cache.get(cache_key)
            if cached is not None:
                logger.debug("page %s from cache (%s users)", page, len(cached))
                return cached

        payload = self._encrypt({})
        resp = self._request(
            "POST",
            "/admin/api/index.php/api/index/user",
            params={"page": page},
            data={"payload": payload},
        )
        if resp.status_code != 200:
            raise SAS4APIError(f"فشل جلب صفحة المستخدمين {page} (HTTP {resp.status_code}): {resp.text[:300]}")

        try:
            body = resp.json()
        except ValueError as exc:
            raise SAS4APIError(f"رد index/user مش JSON (صفحة {page}): {resp.text[:300]}") from exc

        data = body.get("data", [])
        logger.info("index/user page %s returned %s users", page, len(data))
        cache.set(cache_key, data, USERS_PAGE_CACHE_TIMEOUT)
        return data

    def _iter_all_users(self):
        """
        بتجيب كل صفحات index/user وترجعهم واحد واحد (generator). عشان تسريع
        البحث، بتجيب دفعات من CONCURRENT_PAGE_WORKERS صفحة بالتوازي بدل ما
        تستنى كل صفحة لوحدها (كان بياخد وقت طويل جداً مع آلاف المستخدمين).
        بتقف أول ما تلاقي صفحة فاضية جوه أي دفعة.
        """
        started = time.monotonic()
        total = 0
        page = 1

        # نسخّن التوكن قبل ما نبدأ الطلبات المتوازية عشان مايحصلش تسجيل دخول
        # متكرر من كذا thread في نفس اللحظة.
        self.login()

        with ThreadPoolExecutor(max_workers=CONCURRENT_PAGE_WORKERS) as executor:
            while page <= MAX_USER_PAGES:
                if time.monotonic() - started > MAX_SCAN_SECONDS:
                    logger.warning(
                        "Stopped scan after %ss and %s users (around page %s) - "
                        "hit MAX_SCAN_SECONDS limit",
                        MAX_SCAN_SECONDS, total, page,
                    )
                    return

                batch = list(range(page, min(page + CONCURRENT_PAGE_WORKERS, MAX_USER_PAGES + 1)))
                future_to_page = {executor.submit(self.get_users_page, p): p for p in batch}
                results = {}
                for future in as_completed(future_to_page):
                    p = future_to_page[future]
                    results[p] = future.result()  # SAS4APIError (لو حصل) بيتنشر هنا طبيعي

                reached_end = False
                last_page_with_data = page - 1
                for p in batch:
                    users = results[p]
                    if not users:
                        reached_end = True
                        break
                    total += len(users)
                    last_page_with_data = p
                    yield from users

                if reached_end:
                    # الصفحات اللي بعد last_page_with_data وجوه نفس الدفعة (زي
                    # 136-140 في المثال) رجعت فاضية بردو - ده طبيعي ومتوقع،
                    # مش خطأ: بنجيب دفعة كاملة بالتوازي فبنطلب كام صفحة زيادة
                    # عن آخر صفحة فيها بيانات فعلاً قبل ما نعرف إحنا وصلنا لنهاية
                    # القائمة، وده تكلفة بسيطة عادية لتسريع البحث.
                    logger.info(
                        "Finished all index/user pages - last page with data was %s (total %s users)",
                        last_page_with_data, total,
                    )
                    return

                page += CONCURRENT_PAGE_WORKERS

    def find_user_by_phone(self, phone: str) -> dict:
        """
        بيدور على المستخدم برقم الهاتف عن طريق تصفح كل صفحات index/user
        (مفيش فلتر مباشر بالهاتف موثق حالياً - قسم 3.2 من التوثيق).
        """
        normalized = _normalize_phone(phone)
        logger.info("Searching for user by phone (normalized): %s", normalized)
        scanned = 0
        samples = []  # a few raw sample records, used for comparison if no match found
        for user in self._iter_all_users():
            scanned += 1
            raw_phone = user.get("phone")
            raw_username = user.get("username")
            user_phone = _normalize_phone(raw_phone or "")
            user_username = _normalize_phone(raw_username or "")
            if normalized in (user_phone, user_username):
                logger.info("Found matching user after scanning %s accounts: id=%s", scanned, user.get("id"))
                return user
            if len(samples) < 5 and (raw_phone or raw_username):
                samples.append(
                    {"id": user.get("id"), "phone": raw_phone, "username": raw_username}
                )
        logger.warning(
            "No user found for phone %s after scanning %s accounts in index/user. "
            "Sample of real phone/username formats found on the server (for comparison): %s",
            normalized, scanned, samples,
        )
        raise SAS4UserNotFoundError(f"لا يوجد مستخدم مرتبط برقم الهاتف {phone}")

    def get_user_detail(self, user_id):
        """
        ✅ اكتشاف جديد (فحص فعلي 2026-07-10 عن طريق sas4_probe):
        GET /admin/api/index.php/api/user/{id} بيرجع 200 مع بيانات المستخدم
        كاملة - endpoint مباشر وسريع (بدون تشفير payload، وبدون Pagination)
        لجلب مستخدم واحد بالـ id. بيرجع None لو مش موجود أو حصل خطأ، عشان
        الكود اللي بيستخدمه يقدر يعمل fallback لل full scan بدل ما يفشل.
        """
        try:
            resp = self._request("GET", f"/admin/api/index.php/api/user/{user_id}")
        except SAS4APIError:
            logger.exception("Direct GET user/%s failed (connection error)", user_id)
            return None
        if resp.status_code != 200:
            logger.info("Direct GET user/%s returned HTTP %s - will fall back to full scan", user_id, resp.status_code)
            return None
        try:
            body = resp.json()
        except ValueError:
            return None
        return body.get("data")

    def find_user_by_id(self, user_id) -> dict:
        # المحاولة السريعة الأول: جلب مباشر بالـ id (endpoint مؤكد شغال).
        direct = self.get_user_detail(user_id)
        if direct:
            return direct

        # fallback: full scan (لو الـ id مش موجود فعلاً، أو حصلت مشكلة مؤقتة).
        for user in self._iter_all_users():
            if str(user.get("id")) == str(user_id):
                return user
        raise SAS4UserNotFoundError(f"لا يوجد مستخدم بالـ id {user_id}")

    def get_user_overview(self, user_id):
        """
        ✅ اكتشاف مؤكد ونهائي (2026-07-11) عن طريق لقط Network بالكامل (تاب
        Headers) من صفحة "Overview" بتاعة العميل في لوحة تحكم SAS4 نفسها:

            GET /admin/api/index.php/api/user/overview/{id}

        من غير أي تشفير أو payload خالص - بالظبط زي get_user_detail، بس
        مسار مختلف بيرجع تفاصيل أوسع بما فيها:
            - password: الباسورد الحقيقي بتاع العميل (نص واضح) - ده اللي
              بيسمحلنا نولّد توكن عميل حقيقي عن طريق login_customer() بدل
              ما نخمن (يوزرنيم=باسورد)، اللي طلع مش pattern عام.
            - remaining_rxtx: الكوتة المتبقية بالبايت - من غير أي توكن عميل
              خالص، مباشرة من حساب المدير.
            - remaining_days, addons, debt_days, pin_tries, ...

        ⚠️ الباسورد الحقيقي حساس - أي كود بيستخدم القيمة دي لازم يستخدمها
        فوراً (مثلاً لعمل login_customer) وميخزّنهاش في الـ session ولا
        يسجلها في الـ logs.
        """
        resp = self._request("GET", f"/admin/api/index.php/api/user/overview/{user_id}")
        if resp.status_code != 200:
            logger.info("user/overview returned HTTP %s for user_id=%s", resp.status_code, user_id)
            return None
        try:
            body = resp.json()
        except ValueError:
            logger.warning("user/overview response not JSON for user_id=%s", user_id)
            return None
        return body.get("data")

    # ------------------------------------------------------------------
    # 3.3 - تفعيل الباقة الحالية (Admin API - بتوكن مدير)
    # ⚠️ شغالة ومؤكدة، لكن مش دي اللي بيستخدمها تطبيق العميل الأصلي فعلياً -
    # راجع activate_package_customer تحت (User API) اللي هي البديل المطابق
    # لسلوك تطبيق SAS PAY الحقيقي. سايبينها هنا كـ fallback/أداة إدارية بس.
    # ------------------------------------------------------------------
    def activate_package(self, user_id) -> dict:
        payload = self._encrypt({"user_id": user_id})
        resp = self._request(
            "POST",
            "/admin/api/index.php/api/user/activate",
            json={"payload": payload},
        )
        return _parse_action_response(resp, "تفعيل الباقة")

    # ==================================================================
    # User API (Customer) - كل ميثود هنا محتاجة customer token حقيقي (من
    # login_customer)، مش توكن المدير. أي عملية بتخص العميل بالذات (تمديد
    # باقته، قايمة الباقات الاضافية بتاعته) لازم تعدي من هنا لو فيه endpoint
    # حقيقي مؤكد ليها - مش من Admin API بتوكن مدير.
    # ==================================================================

    def login_customer(self, username: str, password: str) -> str:
        """
        ✅ اكتشاف مؤكد (2026-07-11): تسجيل دخول العميل نفسه عن طريق User API
        (endpoint منفصل تماماً عن دخول المدير) - بياخد يوزرنيم وباسورد العميل
        الحقيقيين (نفس بيانات دخول لوحة العميل الأصلية بتاعت SAS4)، وبيرجع
        JWT خاص بالعميل ده بس. اتأكد إن الـ payload بيتشفر بنفس مفتاح AES
        بتاع Admin API (نفس السيرفر، نفس المفتاح).

        الـ JWT ده هو المفتاح لاستخدام User API (dashboard/service/user)
        اللي فيها بيانات الكوتة الحقيقية (راجع get_customer_dashboard).
        """
        body = {
            "username": username,
            "password": password,
            "language": "en",
            "captcha_text": None,
            "session_id": str(uuid.uuid4()),
        }
        payload = self._encrypt(body)
        try:
            resp = requests.post(
                self._url("/user/api/index.php/api/auth/login"),
                json={"payload": payload},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise SAS4APIError(f"تعذر الاتصال بسيرفر SAS4 (دخول العميل): {_safe_exc_text(exc, password)}") from exc

        if resp.status_code != 200:
            raise SAS4AuthError(f"اليوزرنيم أو الباسورد غلط (HTTP {resp.status_code}): {resp.text[:300]}")

        try:
            body_resp = resp.json()
        except ValueError as exc:
            raise SAS4AuthError(f"رد غير متوقع (مش JSON) من دخول العميل: {resp.text[:300]}") from exc

        token = body_resp.get("token")
        if not token:
            raise SAS4AuthError(f"مفيش token في رد دخول العميل: {body_resp}")
        return token

    def _customer_get(self, token: str, path: str):
        """طلب GET بتوكن عميل (مش توكن مدير) - بدون تشفير payload."""
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        try:
            resp = requests.get(self._url(path), headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            raise SAS4APIError(f"تعذر الاتصال بسيرفر SAS4 ({path}): {_safe_exc_text(exc, token)}") from exc

        if resp.status_code == 401:
            raise SAS4AuthError("توكن العميل منتهي أو غير صالح - محتاج تسجيل دخول تاني")
        if resp.status_code != 200:
            raise SAS4APIError(f"فشل {path} (HTTP {resp.status_code}): {resp.text[:300]}")

        try:
            body = resp.json()
        except ValueError as exc:
            raise SAS4APIError(f"رد {path} مش JSON: {resp.text[:300]}") from exc
        return body.get("data")

    def get_customer_dashboard(self, token: str) -> dict:
        """
        ✅ مؤكد (2026-07-11): بترجع remaining_days / remaining_traffic (بايت)
        / balance / unpaid_invoices - البيانات الحقيقية اللي مفيش لها
        endpoint مكافئ على Admin API.
        """
        return self._customer_get(token, "/user/api/index.php/api/dashboard")

    def get_customer_service(self, token: str) -> dict:
        """✅ مؤكد: traffic_limit / price / subscription_status / description."""
        return self._customer_get(token, "/user/api/index.php/api/service")

    def get_customer_user(self, token: str) -> dict:
        """✅ مؤكد: بيانات العميل + permissions (prm_ucp_change_profile, ...)."""
        return self._customer_get(token, "/user/api/index.php/api/user")

    def get_customer_extensions(self, token: str) -> list:
        """
        ✅ اكتشاف مؤكد (2026-07-12) عن طريق التقاط Network حقيقي:
        GET /user/api/index.php/api/extensions بتوكن العميل - بترجع قائمة
        الباقات الاضافية المتاحة للعميل ده بالذات (name/id/description/price)
        - نفس الـ id ده هو اللي بيتبعت كـ profile_id في extend_package_customer.

        ده المصدر الصح والمباشر لقايمة الباقات الاضافية لما يكون عندنا
        customer token - أدق من list_extensions() (اللي بتدور جوه Admin API
        على profiles من type=3 كتخمين/fallback لما مفيش توكن عميل خالص).
        """
        data = self._customer_get(token, "/user/api/index.php/api/extensions")
        if not data:
            return []
        return [
            {
                "id": item["id"],
                "name": item.get("name") or f"Extension {item['id']}",
                "price": _clean_price(item.get("price")),
                "description": item.get("description"),
            }
            for item in data
        ]

    def extend_package_customer(self, token: str, profile_id) -> dict:
        """
        ✅ اكتشاف مؤكد نهائي (2026-07-12) عن طريق التقاط Network حقيقي كامل
        (Request + Payload مفكوك التشفير + Response) من واجهة العميل نفسها:

            POST /user/api/index.php/api/user/extend

        على الـ User API (مش Admin API) وبتوكن العميل (مش توكن المدير).
        الـ payload الصحيح بعد فك التشفير طلع:
            {"profile_id": "<id>", "current_password": true}
        مفيش user_id ولا extension_id خالص - التوكن نفسه بيحدد العميل.
        الرد الناجح: {"status": 200, "message": "rsp_success"}.

        ده بيستبدل تماماً المحاولة القديمة (extend_package على Admin API
        بـ user_id/extension_id) اللي كانت تخمين وطلعت بترجع رد فاضي (200
        من غير أي body) - مش endpoint حقيقي شغال.
        """
        body = {"profile_id": str(profile_id), "current_password": True}
        payload = self._encrypt(body)
        try:
            resp = requests.post(
                self._url("/user/api/index.php/api/user/extend"),
                headers={"Authorization": f"Bearer {token}"},
                json={"payload": payload},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise SAS4APIError(f"تعذر الاتصال بسيرفر SAS4 (تمديد الباقة): {_safe_exc_text(exc, token)}") from exc

        if resp.status_code == 401:
            raise SAS4AuthError("توكن العميل منتهي أو غير صالح - محتاج تسجيل دخول تاني")

        return _parse_user_api_response(resp, "تمديد/إضافة الباقة")

    def get_customer_packages(self, token: str) -> list:
        """
        ✅ اكتشاف مؤكد (2026-07-12): GET /user/api/index.php/api/packages
        بتوكن العميل - بترجع قايمة الباقات الأساسية اللي العميل يقدر يتحول
        ليها (id/name/description/price). ده المصدر الصح لقايمة "تغيير
        الباقة" - مختلف عن get_customer_extensions (باقات إضافية مش أساسية).
        """
        data = self._customer_get(token, "/user/api/index.php/api/packages")
        if not data:
            return []
        return [
            {
                "id": item["id"],
                "name": item.get("name") or f"Package {item['id']}",
                "price": _clean_price(item.get("price")),
                "description": item.get("description"),
            }
            for item in data
        ]

    def change_profile_customer(self, token: str, new_service_id) -> dict:
        """
        ✅ اكتشاف مؤكد نهائي (2026-07-12) عن طريق التقاط Network حقيقي كامل
        (Request Headers + Payload مفكوك التشفير + Response) من واجهة العميل
        نفسها - المفاجأة إن الـ endpoint مش action منفصل زي extend، هو نفس
        مسار GET service بالظبط لكن بـ POST:

            POST /user/api/index.php/api/service   (مش /user/change زي ما كنا
                                                      متخيلين على نمط extend)

        الـ payload:
            {"new_service": "<id>", "current_password": true}

        الرد ممكن يرجع HTTP 200 لكن بحالة رفض منطقي (status != 200 جوه
        الـ JSON نفسه) - زي ما شفنا فعلياً: {"status":-1,
        "message":"rsp_service_change_user_active"} لما الاشتراك الحالي لسه
        شغال. _parse_user_api_response بيتعامل مع الحالة دي برسالة واضحة.
        """
        body = {"new_service": str(new_service_id), "current_password": True}
        payload = self._encrypt(body)
        try:
            resp = requests.post(
                self._url("/user/api/index.php/api/service"),
                headers={"Authorization": f"Bearer {token}"},
                json={"payload": payload},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise SAS4APIError(f"تعذر الاتصال بسيرفر SAS4 (تغيير الباقة): {_safe_exc_text(exc, token)}") from exc

        if resp.status_code == 401:
            raise SAS4AuthError("توكن العميل منتهي أو غير صالح - محتاج تسجيل دخول تاني")

        return _parse_user_api_response(resp, "تغيير الباقة")

    def activate_package_customer(self, token: str) -> dict:
        """
        ✅ اكتشاف مؤكد (2026-07-12) عن طريق التقاط Network حقيقي كامل من
        واجهة العميل نفسها: POST /user/api/index.php/api/user/activate
        بتوكن العميل - ده الـ endpoint الحقيقي اللي تطبيق SAS PAY الأصلي
        بيستخدمه لتفعيل/دفع الباقة الحالية (مش activate_package القديمة
        اللي على Admin API بتوكن مدير).

        الـ payload بعد فك التشفير طلع مختلف عن باقي الـ actions:
            {"uuid": "<uuid4 عشوائي>", "current_password": true}
        مفيش profile_id ولا user_id خالص - العميل بيفعّل باقته الحالية بس
        (المرتبط بيها فعلاً)، والـ uuid ده معرف عملية عشوائي بيتولد في كل
        طلب (زي session_id في login_customer) - مش قيمة ثابتة أو محتاج
        تخزينها، بنولّده جديد في كل استدعاء.
        """
        body = {"uuid": str(uuid.uuid4()), "current_password": True}
        payload = self._encrypt(body)
        try:
            resp = requests.post(
                self._url("/user/api/index.php/api/user/activate"),
                headers={"Authorization": f"Bearer {token}"},
                json={"payload": payload},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise SAS4APIError(f"تعذر الاتصال بسيرفر SAS4 (تفعيل الباقة): {_safe_exc_text(exc, token)}") from exc

        if resp.status_code == 401:
            raise SAS4AuthError("توكن العميل منتهي أو غير صالح - محتاج تسجيل دخول تاني")

        return _parse_user_api_response(resp, "تفعيل الباقة")

    # ==================================================================
    # Admin API - عمليات إدارية بس (بحث عن عميل، بيانات إدارية، قايمة
    # الباقات العامة، تفعيل الباقة الحالية كـ fallback). بتوكن المدير.
    # ==================================================================

    # ------------------------------------------------------------------
    # 4.1 - قائمة الباقات (index/profile) - ✅ مؤكد وشغال (POST + مشفر)
    # ------------------------------------------------------------------
    def list_profiles(self) -> list:
        """
        بترجع كل الباقات (كل الصفحات، مش صفحة 1 بس - index/profile فيها
        Pagination زي index/user بالظبط، شفنا فعلياً total=29 عبر 3 صفحات).
        نتيجة الكل بتتكاش شوية (PROFILES_CACHE_TIMEOUT) عشان مش محتاجين نجيبها
        من جديد كل request - الباقات نادراً ما بتتغير.
        """
        cached = cache.get(PROFILES_CACHE_KEY)
        if cached is not None:
            return cached

        all_profiles = []
        try:
            page = 1
            while page <= MAX_PROFILE_PAGES:
                payload = self._encrypt({})
                resp = self._request(
                    "POST",
                    "/admin/api/index.php/api/index/profile",
                    params={"page": page},
                    data={"payload": payload},
                )
                if resp.status_code != 200:
                    logger.warning("index/profile page %s returned HTTP %s", page, resp.status_code)
                    break
                body = resp.json()
                data = body.get("data", body if isinstance(body, list) else [])
                if not data:
                    break
                all_profiles.extend(data)
                last_page = body.get("last_page")
                if last_page and page >= last_page:
                    break
                if not last_page and len(data) < body.get("per_page", 10):
                    break
                page += 1
        except SAS4APIError:
            logger.exception("index/profile call failed")

        if all_profiles:
            logger.info("index/profile: fetched %s profiles across pages", len(all_profiles))
            cache.set(PROFILES_CACHE_KEY, all_profiles, PROFILES_CACHE_TIMEOUT)
            return all_profiles

        logger.warning("index/profile unavailable or empty - falling back to known_data.py")
        return KNOWN_PROFILES

    def list_extensions(self, profile_id) -> list:
        """
        ⚠️ Fallback بس - استُخدمت قبل ما نكتشف get_customer_extensions()
        (اللي بترجع القايمة الصح والمباشرة بتوكن العميل نفسه). الميثود دي
        بتستخدم Admin API (index/profile) وتفلتر على type == 3 كتخمين مبني
        على ملاحظة من بيانات حقيقية - مفيش تأكيد إنها بترجع بالظبط نفس
        القايمة المخصصة لعميل معين زي get_customer_extensions.

        استخدمها بس لما مفيش customer token متاح خالص (مثلاً فشل تسجيل
        الدخول التلقائي بتوكن العميل) - أفضل من عرض "مفيش باقات" فاضي.
        """
        all_profiles = self.list_profiles()
        dynamic = [p for p in all_profiles if p.get("type") == 3 and p.get("enabled", 1)]
        if dynamic:
            return [
                {
                    "id": p["id"],
                    "name": p.get("name") or f"Extension {p['id']}",
                    "price": _clean_price(p.get("price")),
                }
                for p in dynamic
            ]

        logger.info(
            "No type=3 (extension) profiles found dynamically - falling back to known_data.py for profile_id=%s",
            profile_id,
        )
        extensions = KNOWN_EXTENSIONS_BY_PROFILE.get(int(profile_id))
        if extensions is None:
            logger.warning("No known extensions for profile_id=%s in known_data.py either", profile_id)
            return []
        return extensions

    def estimate_total_with_tax(self, base_price: float) -> float:
        """تقدير تقريبي فقط (مش من endpoint مؤكد) - راجع known_data.py."""
        return round(base_price * (1 + ESTIMATED_TAX_PERCENT / 100), 2)


# تحويل الأرقام العربية/الفارسية (٠-٩ / ۰-۹) لأرقام إنجليزية عادية - مشكلة
# شائعة جداً لو المستخدم كاتب رقمه من كيبورد عربي.
_ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"
_PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
_DIGIT_TRANSLATION = {
    **{ord(d): str(i) for i, d in enumerate(_ARABIC_DIGITS)},
    **{ord(d): str(i) for i, d in enumerate(_PERSIAN_DIGITS)},
}


def _normalize_phone(phone: str) -> str:
    """
    بتوحّد صيغة رقم الهاتف عشان المقارنة تبقى دقيقة، بتعمل:
    - تحويل أرقام عربية/فارسية لإنجليزية
    - إزالة أي حاجة مش رقم (مسافات، شرطات، أقواس، +...)
    - الاكتفاء بآخر 10 أرقام بس، عشان الرقم يتقارن صح بغض النظر عن الصيغة
      (01xxxxxxxxx المحلي، أو 201xxxxxxxxx / +201xxxxxxxxx الدولي) - رقم
      الموبايل المصري دايماً 10 أرقام لو شلنا الصفر البادئ أو كود الدولة 20.
    """
    phone = (phone or "").strip().translate(_DIGIT_TRANSLATION)
    digits_only = "".join(ch for ch in phone if ch.isdigit())
    return digits_only[-10:] if len(digits_only) > 10 else digits_only


def _safe_exc_text(exc: Exception, *secrets: str) -> str:
    """
    Hardening: بترجع str(exc) بعد ما تشيل أي نص من الـ secrets المدّاة (زي
    customer token أو باسورد) لو ظهر جواها بالصدفة. احتياط إضافي (defense
    in depth) - مستبعد إن مكتبة requests تحط الـ Authorization header أو
    الباسورد جوه نص رسالة استثناء زي ConnectionError، لكن لو حصل يوماً
    (bug مستقبلي في المكتبة نفسها مثلاً)، النص الحساس مش هيوصل لأي مستخدم
    ولا يتسجل في أي log عن طريق الاستثناءات اللي بنبنيها إحنا.
    """
    text = str(exc)
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***REDACTED***")
    return text


def _clean_price(price):
    """
    بيحوّل سعر جاي من index/profile (زي "35.000" نص) لرقم نضيف للعرض
    ("35" لو صحيح، أو "35.5" لو فيه كسر) - بدل ما يظهر "35.000 جنيه".
    """
    try:
        value = float(price)
    except (TypeError, ValueError):
        return price
    return int(value) if value == int(value) else round(value, 2)


def _parse_action_response(resp: requests.Response, action_label: str) -> dict:
    if resp.status_code == 401:
        raise SAS4AuthError("انتهت صلاحية جلسة المدير - حاول تاني")
    try:
        body = resp.json()
    except ValueError:
        body = {"raw": resp.text}

    if resp.status_code >= 400:
        message = body.get("message") if isinstance(body, dict) else None
        raise SAS4APIError(f"فشل {action_label} (HTTP {resp.status_code}): {message or body}")

    return body


# رسايل رفض معروفة من الـ User API - السيرفر بيرجع HTTP 200 حتى لو العملية
# اتفضت منطقياً (زي محاولة تغيير باقة والاشتراك الحالي لسه شغال) - بنترجم
# الكود الداخلي (message) لرسالة عربية واضحة للمستخدم بدل ما تظهر كنص برمجي.
_USER_API_ERROR_MESSAGES = {
    "rsp_service_change_user_active": (
        "مينفعش تغيّر الباقة والاشتراك الحالي لسه شغال - استنى لحد ما "
        "الباقة الحالية تنتهي، أو قفّلها الأول لو محتاج تغيّر فوراً."
    ),
    "rsp_insufficient_balance": "رصيدك الحالي مش كافي لإتمام العملية دي - اشحن رصيدك الأول وحاول تاني.",
}


def _parse_user_api_response(resp: requests.Response, action_label: str) -> dict:
    """
    زي _parse_action_response بالظبط، لكن بتتحقق كمان من حقل `status` جوه
    الـ JSON نفسه (مش بس HTTP status code) - اكتشفنا إن الـ User API بيرجع
    HTTP 200 حتى في حالات الرفض المنطقي، وبيحط الكود الحقيقي في الـ body
    (مثال حقيقي: {"status":-1,"message":"rsp_service_change_user_active"}).
    """
    if resp.status_code == 401:
        raise SAS4AuthError("توكن العميل منتهي أو غير صالح - محتاج تسجيل دخول تاني")

    try:
        body = resp.json()
    except ValueError:
        body = {"raw": resp.text}

    if resp.status_code >= 400:
        message = body.get("message") if isinstance(body, dict) else None
        raise SAS4APIError(f"فشل {action_label} (HTTP {resp.status_code}): {message or body}")

    inner_status = body.get("status") if isinstance(body, dict) else None
    if inner_status is not None and inner_status != 200:
        message_code = body.get("message") if isinstance(body, dict) else None
        friendly = _USER_API_ERROR_MESSAGES.get(message_code)
        raise SAS4APIError(friendly or f"فشل {action_label}: {message_code or body}")

    return body


# نسخة واحدة مشتركة (singleton بسيط) - مفيش داعي نعمل instance جديد كل مرة
sas4_client = SAS4Client()
