"""
Views بوابة العميل.

اتحولت من mock data لاستخدام SAS4Client الحقيقي (portal/sas4/client.py).
الـ endpoints المستخدمة هنا اتقسمت حسب حالتها في التوثيق:
    - تسجيل الدخول برقم الهاتف + بيانات الحساب + التفعيل مبنية على
      endpoints مؤكدة (login / index/user / user/activate).
    - التمديد (الباقات الاضافية) مبنية على endpoint شغال جزئياً
      (user/extend)، ممكن يفشل لبعض الحالات، بنوضح رسالة خطأ واضحة لو حصل.
    - تغيير الباقة الـ endpoint لسه مش مكتشف، فالزرار موجود بس بيرجع
      رسالة "قريباً" بدل ما نخمن endpoint وهمي.
    - قيمة الكوتة الكلية والنسبة المئوية لسه مش مؤكدة على السيرفر المباشر،
      فبنعرض حالة "قيد التطوير" بدل أرقام وهمية.
"""

import datetime
import functools
import json
import logging

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from .sas4.client import SAS4APIError, SAS4AuthError, SAS4UserNotFoundError, sas4_client
from .sas4.known_data import ESTIMATED_CHARGE_FEE_PERCENT, KNOWN_PROFILES

logger = logging.getLogger("portal.views")

SESSION_USER_ID_KEY = "sas4_user_id"
SESSION_CUSTOMER_TOKEN_KEY = "sas4_customer_token"
# بنسجل إننا جربنا نجيب توكن العميل تلقائي (نجح أو فشل) عشان منعيدش المحاولة
# كل مرة الداشبورد بيتحمل - محاولة واحدة بس لكل جلسة دخول.
SESSION_CUSTOMER_TOKEN_TRIED_KEY = "sas4_customer_token_tried"


def json_error_boundary(view_func):
    """
    شبكة أمان لكل الـ API views: أي Exception مش متوقع (مش SAS4APIError/...)
    كان بيسيب Django يرجّع صفحة الـ debug الكاملة (HTML) بدل JSON، وده كان
    بيكسر الـ fetch() في الجافاسكريبت (JSON.parse بيفشل) ويظهر رسالة عامة
    غامضة "تعذر الاتصال بالسيرفر" من غير ما نعرف السبب الحقيقي.
    الديكوريتور ده بيضمن إن أي endpoint من دول دايماً بيرجع JSON، حتى لو
    حصل خطأ مش متوقع، عشان نقدر نشوف رسالة الخطأ الحقيقية في المتصفح.
    """

    @functools.wraps(view_func)
    def wrapper(request, *args, **kwargs):
        try:
            return view_func(request, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Unhandled error in %s", view_func.__name__)
            return JsonResponse(
                {"ok": False, "error": f"خطأ غير متوقع في السيرفر: {exc}"},
                status=500,
            )

    return wrapper


def html_error_boundary(view_func):
    """
    نفس فكرة json_error_boundary بس للـ views اللي بترجع HTML (login/dashboard/
    logout) - أمان إضافي (Hardening): لو حصل Exception مش متوقع (مش
    SAS4APIError/SAS4AuthError/SAS4UserNotFoundError اللي كل view أصلاً بيتعامل
    معاها بنفسه)، من غير الديكوريتور ده Django (وDEBUG=True حالياً) كان هيعرض
    صفحة الـ debug الكاملة بتاعته في المتصفح - وده بيشمل قيم كل المتغيرات
    المحلية وقت الخطأ في كل نقطة في الـ traceback. ده خطير جداً في dashboard_view
    تحديداً لأنه بيتعامل مع باسورد العميل الحقيقي لحظياً (راجع _acquire_customer_token).

    الديكوريتور ده بيمنع صفحة الـ debug دي بالكامل (بغض النظر عن قيمة DEBUG)
    وبيعرض بدلها صفحة خطأ عامة آمنة من غير أي تفاصيل تقنية، وبيسجل تفاصيل
    الخطأ (اسم الفانكشن بس، مش قيم المتغيرات) في اللوج للمطور.
    لا يغيّر أي سلوك عادي (happy path) - بس بيلقط الحالات الاستثنائية.
    """

    @functools.wraps(view_func)
    def wrapper(request, *args, **kwargs):
        try:
            return view_func(request, *args, **kwargs)
        except Exception:  # noqa: BLE001
            logger.exception("Unhandled error in %s", view_func.__name__)
            return render(
                request,
                "portal/dashboard_error.html",
                {"error": "حصل خطأ غير متوقع في السيرفر - حاول تاني كمان شوية."},
                status=500,
            )

    return wrapper


def _get_session_user_id(request):
    return request.session.get(SESSION_USER_ID_KEY)


def _json_body(request):
    try:
        return json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return {}


def _subscription_is_active(status):
    """
    نفس التوصية الموضحة في التوثيق قسم 9.1: الاشتراك يعتبر نشط فعلاً لو
    status و traffic و expiration كلهم true، مش status لوحدها.
    """
    if not status:
        return False
    return bool(status.get("status") and status.get("traffic") and status.get("expiration"))


def _days_left(expiration_str):
    if not expiration_str:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            exp = datetime.datetime.strptime(expiration_str[:19], fmt)
        except ValueError:
            continue
        now_naive = timezone.localtime(timezone.now()).replace(tzinfo=None)
        delta = exp - now_naive
        return max(delta.days, 0)
    return None


def _current_package_price(profile_id, all_profiles):
    for p in all_profiles:
        if p.get("id") == profile_id:
            return p.get("price")
    fallback_map = {77: 170}
    for p in KNOWN_PROFILES:
        fallback_map[p["id"]] = p["price"]
    return fallback_map.get(profile_id)


def _build_real_usage(real_usage, fallback_expiration):
    """
    بيبني usage context من بيانات User API الحقيقية (dashboard + service) لو
    متاحة (يعني العميل دخل باليوزر/الباسورد مش بالتليفون بس). راجع
    SAS4Client.get_customer_dashboard/get_customer_service.
    """
    dash = (real_usage or {}).get("dashboard") or {}
    service = (real_usage or {}).get("service") or {}

    total_bytes = service.get("traffic_limit")
    remaining_bytes = dash.get("remaining_traffic")

    remaining_gb = round(remaining_bytes / (1024 ** 3), 2) if remaining_bytes is not None else None
    total_gb = round(total_bytes / (1024 ** 3), 2) if total_bytes else None

    percent_used = None
    percent_remaining = None
    if total_bytes and remaining_bytes is not None and total_bytes > 0:
        used = max(total_bytes - remaining_bytes, 0)
        percent_used = round(min(used / total_bytes * 100, 100), 1)
        percent_remaining = round(max(100 - percent_used, 0), 1)

    days_to_renew = dash.get("remaining_days")
    if days_to_renew is None:
        days_to_renew = _days_left(fallback_expiration)

    return {
        "days_to_renew": days_to_renew,
        "quota_available": total_gb is not None and remaining_gb is not None,
        "remaining_gb": remaining_gb,
        "total_gb": total_gb,
        "percent_used": percent_used,
        # النسبة المتبقية - شريط "متبقى الباقة" بيعرض القد ده باللون الأحمر
        # (زي التصميم الأصلي: شريط ممتلئ بالكامل لباقة جديدة، وبيقل مع
        # الاستهلاك) - مش نسبة المستهلك.
        "percent_remaining": percent_remaining,
        "unpaid_invoices": dash.get("unpaid_invoices"),
    }


def _build_addon_packages(profile_id, customer_token):
    """
    مصدر الباقات الاضافية: لو عندنا customer token حقيقي، نستخدم
    get_customer_extensions() (User API - القايمة الصح المخصصة للعميل ده
    بالذات، اكتشاف 2026-07-12). لو مفيش توكن عميل (فشل تسجيل الدخول
    التلقائي)، نرجع لـ list_extensions() كـ Admin API fallback بس.
    """
    if customer_token:
        try:
            extensions = sas4_client.get_customer_extensions(customer_token)
            if extensions:
                return extensions
            logger.info("get_customer_extensions returned empty - falling back to Admin API list_extensions")
        except SAS4AuthError:
            logger.info("Customer token invalid while fetching extensions - falling back to Admin API list_extensions")
        except SAS4APIError:
            logger.exception("get_customer_extensions failed - falling back to Admin API list_extensions")

    return sas4_client.list_extensions(profile_id) if profile_id else []


def _build_available_packages(profile_id, customer_token, all_profiles):
    """
    مصدر باقات "تغيير الباقة": لو عندنا customer token، نستخدم
    get_customer_packages() (User API - اكتشاف 2026-07-12، القايمة الصح
    المخصصة للعميل). من غير توكن، نرجع لقايمة Admin API العامة (كل الباقات
    عدا الحالية) كـ fallback بس - أقل دقة لأنها مش مفلترة على العميل تحديداً.
    """
    if customer_token:
        try:
            packages = sas4_client.get_customer_packages(customer_token)
            if packages:
                return [p for p in packages if p.get("id") != profile_id]
            logger.info("get_customer_packages returned empty - falling back to Admin API profile list")
        except SAS4AuthError:
            logger.info("Customer token invalid while fetching packages - falling back to Admin API profile list")
        except SAS4APIError:
            logger.exception("get_customer_packages failed - falling back to Admin API profile list")

    return [p for p in all_profiles if p.get("id") != profile_id]


def _build_dashboard_context(user, real_usage=None, customer_token=None):
    profile_id = user.get("profile_id")
    profile_details = user.get("profile_details") or {}
    profile_name = user.get("profile_name") or profile_details.get("name") or "-"

    all_profiles = sas4_client.list_profiles()
    current_price = _current_package_price(profile_id, all_profiles)
    status = user.get("status") or {}

    service = (real_usage or {}).get("service") or {}
    # لو عندنا بيانات User API حقيقية، السعر والحالة من هناك أدق (نفس السيرفر
    # بس مصدر مباشر أكتر من الـ list العامة).
    if service.get("price"):
        current_price = service["price"]
    is_active = _subscription_is_active(service.get("subscription_status") or status)

    account = {
        "name": user.get("firstname") or user.get("username") or "-",
        "account_id": user.get("id"),
        "balance": user.get("balance", 0),
        "currency": "جنيه",
    }

    current_package = {
        "id": profile_id,
        "name": profile_name,
        "price": current_price,
        "is_active": is_active,
    }

    if real_usage:
        usage = _build_real_usage(real_usage, user.get("expiration"))
    else:
        usage = {
            "days_to_renew": _days_left(user.get("expiration")),
            "quota_available": False,
        }

    available_packages = _build_available_packages(profile_id, customer_token, all_profiles)
    addon_packages = _build_addon_packages(profile_id, customer_token)
    contact_phone = user.get("phone") or user.get("username") or ""

    estimated_total_with_tax = None
    if current_price:
        estimated_total_with_tax = sas4_client.estimate_total_with_tax(current_price)

    return {
        "account": account,
        "current_package": current_package,
        "usage": usage,
        "available_packages": available_packages,
        "addon_packages": addon_packages,
        "contact_phone": contact_phone,
        "estimated_total_with_tax": estimated_total_with_tax,
        "estimated_charge_fee_percent": ESTIMATED_CHARGE_FEE_PERCENT,
    }


def _acquire_customer_token(user_id, username):
    """
    بتجيب توكن عميل حقيقي عن طريق باسورد العميل الحقيقي (من user/overview -
    Admin API) ثم login_customer (User API). Hardening: الباسورد نفسه بيتقرا
    ويتستخدم جوه الفانكشن الصغيرة دي بس - مش بيتسرب لسكوب dashboard_view
    (اللي بيفضل شغال وقت أطول بكتير، وأي استثناء فيه بعد كده كان ممكن يظهر
    الباسورد في صفحة الـ debug). عمر المتغير بينتهي فوراً هنا (del بعد
    الاستخدام) - نجح الطلب أو فشل. الباسورد ميترجعش من الفانكشن دي ولا
    بيتخزن في أي مكان (لا session، لا cache، لا logger) - غير التوكن الناتج
    بس (لو نجح) اللي هو المفروض يترجع.
    """
    overview = sas4_client.get_user_overview(user_id)
    secret = (overview or {}).get("password")
    overview = None  # مش محتاجينه تاني - نمسحه فوراً

    if not username or not secret:
        secret = None
        return None

    try:
        return sas4_client.login_customer(username, secret)
    finally:
        # بيتنفذ سواء نجح login_customer أو رمى استثناء - الباسورد ميفضلش
        # في الذاكرة أكتر من اللازم في الحالتين.
        secret = None


@html_error_boundary
def login_view(request):
    context = {
        "default_license": "7578",
        "company_name": "i-Connect Network",
    }
    return render(request, "portal/login.html", context)


@require_GET
@html_error_boundary
def dashboard_view(request):
    user_id = _get_session_user_id(request)
    if not user_id:
        messages.warning(request, "لازم تسجل دخول الأول")
        return redirect("portal:login")

    try:
        user = sas4_client.find_user_by_id(user_id)
    except SAS4UserNotFoundError:
        request.session.pop(SESSION_USER_ID_KEY, None)
        request.session.pop(SESSION_CUSTOMER_TOKEN_KEY, None)
        request.session.pop(SESSION_CUSTOMER_TOKEN_TRIED_KEY, None)
        messages.error(request, "الحساب مش موجود دلوقتي - سجل دخول تاني")
        return redirect("portal:login")
    except (SAS4APIError, SAS4AuthError) as exc:
        logger.exception("dashboard_view: SAS4 error")
        return render(request, "portal/dashboard_error.html", {"error": str(exc)})

    customer_token = request.session.get(SESSION_CUSTOMER_TOKEN_KEY)

    # محاولة تلقائية (مرة واحدة بس لكل جلسة دخول) نجيب بيها توكن عميل حقيقي
    # عن طريق User API، من غير ما نطلب من العميل يدخل أي حاجة إضافية -
    # التفاصيل (باسورد العميل الحقيقي من user/overview + login_customer)
    # كلها معزولة جوه _acquire_customer_token() عشان الباسورد الحقيقي
    # ميفضلش موجود في سكوب الفانكشن دي (راجع تعليق _acquire_customer_token).
    # التوكن الناتج بس (مش الباسورد) هو اللي بيتخزن في السيشن. بنحاول مرة
    # واحدة بس لكل جلسة دخول (SESSION_CUSTOMER_TOKEN_TRIED_KEY) عشان منكررش
    # الطلب كل مرة الصفحة بتتحمل.
    if not customer_token and not request.session.get(SESSION_CUSTOMER_TOKEN_TRIED_KEY):
        request.session[SESSION_CUSTOMER_TOKEN_TRIED_KEY] = True
        try:
            customer_token = _acquire_customer_token(user_id, user.get("username"))
            if customer_token:
                request.session[SESSION_CUSTOMER_TOKEN_KEY] = customer_token
                logger.info("Auto customer-token login succeeded for user_id=%s", user_id)
            else:
                logger.info("Could not acquire a customer token for user_id=%s - quota data unavailable this session", user_id)
        except SAS4AuthError:
            logger.info("Auto customer-token login failed for user_id=%s", user_id)
        except SAS4APIError:
            logger.exception("Auto customer-token/overview fetch failed for user_id=%s", user_id)

    # لو عندنا توكن عميل حقيقي (سواء موجود من الأول في السيشن أو لقيناه دلوقتي)
    # نجيب بيه بيانات الكوتة/النسبة/الأيام الحقيقية من User API. لو التوكن
    # منتهي أو حصل أي خطأ، بنشيله ونرجع للوضع العادي من غير ما نكسر الصفحة.
    real_usage = None
    if customer_token:
        try:
            real_usage = {
                "dashboard": sas4_client.get_customer_dashboard(customer_token),
                "service": sas4_client.get_customer_service(customer_token),
            }
        except SAS4AuthError:
            # التوكن منتهي/غير صالح - أول حاجة نعملها نشيله فوراً (مش نعيد
            # استخدامه تاني بأي شكل). وبنشيل SESSION_CUSTOMER_TOKEN_TRIED_KEY
            # كمان (كانت ناقصة قبل كده) عشان أول تحميل جاي للداشبورد يحاول
            # يجيب توكن جديد تلقائياً "بالطريقة الطبيعية" بدل ما يفضل عالق
            # على إنه "جرب قبل كده" ومايحاولش تاني لباقي الجلسة.
            logger.info("Customer token expired/invalid for user_id=%s - dropping it so it can be re-acquired next time", user_id)
            request.session.pop(SESSION_CUSTOMER_TOKEN_KEY, None)
            request.session.pop(SESSION_CUSTOMER_TOKEN_TRIED_KEY, None)
            customer_token = None
        except SAS4APIError:
            logger.exception("dashboard_view: failed fetching real usage via User API for user_id=%s - falling back", user_id)

    context = _build_dashboard_context(user, real_usage=real_usage, customer_token=customer_token)
    return render(request, "portal/dashboard.html", context)


@html_error_boundary
def logout_view(request):
    # Hardening: flush() بيمسح كل بيانات السيشن الحالية *و* بيلغي مفتاح
    # السيشن نفسه (session id/cookie) ويطلع بواحد جديد فاضي - أقوى من
    # .pop() لمفاتيح معينة بس، اللي كان بيسيب نفس مفتاح السيشن (session id)
    # شغال (فاضي بس شغال) وممكن يتعاد استخدامه لو حد قدر يلاقي نفس القيمة
    # القديمة بأي شكل (session fixation).
    request.session.flush()
    return redirect("portal:login")


@require_POST
@json_error_boundary
def api_login_by_phone(request):
    body = _json_body(request)
    phone = (body.get("phone") or "").strip()
    if not phone:
        return JsonResponse({"ok": False, "error": "من فضلك ادخل رقم الهاتف"}, status=400)

    try:
        user = sas4_client.find_user_by_phone(phone)
    except SAS4UserNotFoundError:
        return JsonResponse({"ok": False, "error": "الرقم ده مش مسجل عندنا"}, status=404)
    except SAS4AuthError as exc:
        logger.exception("api_login_by_phone: auth error")
        return JsonResponse({"ok": False, "error": "مشكلة في اتصال المدير بسيرفر SAS: %s" % exc}, status=502)
    except SAS4APIError as exc:
        logger.exception("api_login_by_phone: API error")
        return JsonResponse({"ok": False, "error": "تعذر الاتصال بسيرفر SAS: %s" % exc}, status=502)

    # مهم: لو الجلسة (الـ session/كوكيز) دي كانت مستخدمة قبل كده لحساب تاني
    # في نفس المتصفح، لازم نصفّر علامة "جربنا نجيب توكن العميل" وأي توكن
    # قديم - وإلا الداشبورد هيفتكر إنه "جرب قبل كده" (لحساب مختلف تماماً)
    # ومش هيحاول تاني للحساب الجديد ده خالص.
    request.session.pop(SESSION_CUSTOMER_TOKEN_KEY, None)
    request.session.pop(SESSION_CUSTOMER_TOKEN_TRIED_KEY, None)
    request.session[SESSION_USER_ID_KEY] = user["id"]

    # Hardening: cycle_key() بيولّد session id/cookie جديد فوراً بعد نجاح
    # الدخول (وبيحتفظ بالبيانات اللي حطيناها فوق - السيشن الجديد بياخدها
    # معاه). ده بيمنع session fixation: لو حد قدر يخلي متصفح الضحية يستخدم
    # session id معروف له من قبل الدخول، الـ id ده مبقاش صالح تاني بعد
    # الدخول - لازم id جديد اتولد وقت الدخول نفسه.
    request.session.cycle_key()

    return JsonResponse({"ok": True, "redirect": reverse("portal:dashboard")})


@require_POST
@json_error_boundary
def api_activate(request):
    """
    تفعيل/دفع الباقة الحالية - بيستخدم User API (activate_package_customer)
    بتوكن العميل، ده الـ endpoint الحقيقي اللي تطبيق SAS PAY الأصلي بيستخدمه
    (اكتشاف 2026-07-12، راجع client.py) - نفس نمط api_extend/api_change_profile.
    """
    user_id = _get_session_user_id(request)
    if not user_id:
        return JsonResponse({"ok": False, "error": "الجلسة انتهت - سجل دخول تاني"}, status=401)

    customer_token = request.session.get(SESSION_CUSTOMER_TOKEN_KEY)
    if not customer_token:
        return JsonResponse(
            {
                "ok": False,
                "error": "تعذر تجهيز جلسة الدفع لحسابك دلوقتي - رجّع حمّل صفحة الحساب تاني وحاول من جديد.",
            },
            status=409,
        )

    try:
        result = sas4_client.activate_package_customer(customer_token)
    except SAS4AuthError as exc:
        request.session.pop(SESSION_CUSTOMER_TOKEN_KEY, None)
        request.session.pop(SESSION_CUSTOMER_TOKEN_TRIED_KEY, None)
        return JsonResponse({"ok": False, "error": str(exc)}, status=401)
    except SAS4APIError as exc:
        logger.exception("api_activate failed for user_id=%s", user_id)
        return JsonResponse({"ok": False, "error": str(exc)}, status=502)

    return JsonResponse({"ok": True, "result": result})


@require_POST
@json_error_boundary
def api_extend(request):
    """
    تمديد/إضافة باقة - بيستخدم User API (extend_package_customer) بتوكن
    العميل، مش Admin API - ده الـ endpoint المؤكد الوحيد الشغال فعلياً
    (اكتشاف 2026-07-12، راجع client.py). محتاج customer token موجود في
    السيشن مسبقاً (بيتجاب تلقائياً في dashboard_view أول ما العميل يدخل).
    """
    user_id = _get_session_user_id(request)
    if not user_id:
        return JsonResponse({"ok": False, "error": "الجلسة انتهت - سجل دخول تاني"}, status=401)

    customer_token = request.session.get(SESSION_CUSTOMER_TOKEN_KEY)
    if not customer_token:
        return JsonResponse(
            {
                "ok": False,
                "error": "تعذر تجهيز جلسة الدفع لحسابك دلوقتي - رجّع حمّل صفحة الحساب تاني وحاول من جديد.",
            },
            status=409,
        )

    body = _json_body(request)
    profile_id = body.get("profile_id") or body.get("extension_id")
    if not profile_id:
        return JsonResponse({"ok": False, "error": "من فضلك اختار الباقة الاضافية الأول"}, status=400)

    try:
        result = sas4_client.extend_package_customer(customer_token, profile_id)
    except SAS4AuthError as exc:
        # التوكن انتهى - نشيله من السيشن عشان أول تحميل جاي للداشبورد يحاول
        # يجيب واحد جديد تلقائياً بدل ما يفضل يستخدم توكن ميت.
        request.session.pop(SESSION_CUSTOMER_TOKEN_KEY, None)
        request.session.pop(SESSION_CUSTOMER_TOKEN_TRIED_KEY, None)
        return JsonResponse({"ok": False, "error": str(exc)}, status=401)
    except SAS4APIError as exc:
        logger.exception("api_extend failed for user_id=%s, profile_id=%s", user_id, profile_id)
        return JsonResponse({"ok": False, "error": str(exc)}, status=502)

    return JsonResponse({"ok": True, "result": result})


@require_POST
@json_error_boundary
def api_change_profile(request):
    """
    تغيير الباقة الأساسية - بيستخدم User API (change_profile_customer)
    بتوكن العميل، بنفس نمط api_extend. راجع client.py للتفاصيل - الـ payload
    مؤكد 100% من فك تشفير طلب حقيقي، والـ URL مبني على نفس نمط extend
    (لسه محتاج تأكيد مباشر لو رجع 404/405).
    """
    user_id = _get_session_user_id(request)
    if not user_id:
        return JsonResponse({"ok": False, "error": "الجلسة انتهت - سجل دخول تاني"}, status=401)

    customer_token = request.session.get(SESSION_CUSTOMER_TOKEN_KEY)
    if not customer_token:
        return JsonResponse(
            {
                "ok": False,
                "error": "تعذر تجهيز جلسة الدفع لحسابك دلوقتي - رجّع حمّل صفحة الحساب تاني وحاول من جديد.",
            },
            status=409,
        )

    body = _json_body(request)
    new_profile_id = body.get("new_profile_id") or body.get("new_service")
    if not new_profile_id:
        return JsonResponse({"ok": False, "error": "من فضلك اختار الباقة الأول"}, status=400)

    try:
        result = sas4_client.change_profile_customer(customer_token, new_profile_id)
    except SAS4AuthError as exc:
        request.session.pop(SESSION_CUSTOMER_TOKEN_KEY, None)
        request.session.pop(SESSION_CUSTOMER_TOKEN_TRIED_KEY, None)
        return JsonResponse({"ok": False, "error": str(exc)}, status=401)
    except SAS4APIError as exc:
        logger.exception("api_change_profile failed for user_id=%s, new_profile_id=%s", user_id, new_profile_id)
        return JsonResponse({"ok": False, "error": str(exc)}, status=502)

    return JsonResponse({"ok": True, "result": result})
