# iConnect Portal (مرحلة التصميم)

مشروع Django بيعرض تصميم صفحتين: تسجيل الدخول (login) وصفحة الحساب (dashboard)
بنفس شكل وألوان تصميم SAS PAY الأصلي، جاهز نبني عليه الباك اند بعدين.

## التشغيل

```bash
python -m venv venv
source venv/bin/activate      # على ويندوز: venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

بعد كده افتح: `http://127.0.0.1:8000/` (صفحة تسجيل الدخول) و
`http://127.0.0.1:8000/dashboard/` (صفحة الحساب).

## هيكل المشروع

```
iconnect_portal/
├── iconnect_portal/        # إعدادات المشروع (settings/urls/wsgi/asgi)
├── portal/                 # الاپ الأساسي
│   ├── templates/portal/   # base.html / login.html / dashboard.html
│   ├── static/portal/      # css / js
│   ├── views.py            # داتا وهمية (mock) دلوقتي لحد ما نبني الباك اند
│   └── urls.py
└── manage.py
```

## ملاحظات مهمة قبل مرحلة الباك اند

- كل الداتا اللي ظاهرة (اسم الحساب، الباقات، الرصيد، اسعار الدفع...) دلوقتي
  **mock data** موجودة جوه `portal/views.py`. لازم تتستبدل بموديلز حقيقية +
  تكامل مع API بتاع سيرفر SAS.
- ملفات JS (`login.js` / `dashboard.js`) فيها تعليقات `TODO (backend)` في كل
  مكان محتاج ندخل فيه نداء `fetch`/`axios` حقيقي بدل الـ mock الحالي.
- ايقونات المحافظ (فودافون كاش / اورانج كاش / اتصالات كاش / فورى...) دلوقتي
  بادجات نصية ملونة بدل شعارات الشركات الحقيقية، لأننا معندناش صور الشعارات
  الأصلية ومش مناسب ناخدها من موقع تاني. لو عندك ملفات الشعارات ابعتهملي
  وهضيفهم بدل الـ badge.
- الخطوط والمكتبات (Bootstrap 5 / Font Awesome 4 / خط Cairo / SweetAlert)
  متجابة من CDN عام بدل سيرفر sas-pay.com.
