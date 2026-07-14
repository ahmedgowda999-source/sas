"""
داتا مرجعية معروفة (Reference / Fallback Data) — مش جايه من endpoint مباشر
مؤكد على 41.33.60.43 لسه، لكنها داتا حقيقية فعلاً لنفس الترخيص (7578) اتلقطت
من ملاحظة شبكة SAS PAY (توثيق SAS4_API_Documentation.md - قسم 9.3 و 9.4).

بتتستخدم كـ fallback في SAS4Client.list_profiles() / list_extensions() لو
الـ endpoint التجريبي (index/profile وغيره) فشل أو لسه مش مكتشف، عشان الموقع
يفضل شغال بأسعار وأسماء حقيقية بدل ما يقف تماماً.

⚠️ لازم تتحدث يدوياً لو الشركة غيّرت أسعار الباقات، لحد ما نلاقي endpoint
مباشر مؤكد على 41.33.60.43 (index/profile أو المكافئ ليه) يجيبها ديناميكياً.
"""

# باقات أساسية (Profiles) - المصدر: get-profiles (SAS PAY) - مرجع فقط
KNOWN_PROFILES = [
    {"id": 78, "name": "Upto Speed 100-GIGA", "description": "سرعه 10 ميجا باقه 100 جيجا", "price": 230},
    {"id": 79, "name": "Upto Speed 150-GIGA", "description": "سرعه 10 ميجا باقه 150 جيجا", "price": 310},
    {"id": 80, "name": "Upto Speed 200-GIGA", "description": "سرعه 10 ميجا باقه 200 جيجا", "price": 390},
    {"id": 81, "name": "Upto Speed 250-GIGA", "description": "سرعه 15 ميجا باقه 250 جيجا", "price": 470},
    {"id": 82, "name": "Upto Speed 300-GIGA", "description": "سرعه 15 ميجا باقه 300 جيجا", "price": 540},
    {"id": 84, "name": "Upto Speed 400-GIGA", "description": "سرعه 15 ميجا باقه 400 جيجا", "price": 700},
]

# باقات إضافية (Extensions) مرتبطة بباقة أساسية معينة عن طريق profile_id
# المصدر: get-extensions/{profile_id} (SAS PAY) - مرجع فقط.
# ملحوظة مهمة من التوثيق: استخدم "price" (النهائي) مش الرقم جوه description.
KNOWN_EXTENSIONS_BY_PROFILE = {
    77: [  # Upto Speed 50-GIGA
        {"id": 65, "name": "add 20 GIGA", "description": "باقه اضافيه 20 جيجا بسعر 50 جنيه", "price": 70},
        {"id": 67, "name": "add 50 GIGA", "description": "باقه اضافيه 50 جيجا بسعر 120 جنيه", "price": 170},
        {"id": 68, "name": "add 70 GIGA", "description": "باقه اضافيه 70 جيجا بسعر 160 جنيه", "price": 210},
        {"id": 69, "name": "add 100 GIGA", "description": "باقه اضافيه 100 جيجا بسعر 190 جنيه", "price": 300},
    ],
}

# نسب ضريبة/عمولة تقديرية بس (مش مؤكدة على 41.33.60.43 مباشرة - مصدرها
# get-act-data بتاع SAS PAY). تُستخدم لعرض تقدير تقريبي للمبلغ الإجمالي فقط.
ESTIMATED_TAX_PERCENT = 2.5

# عمولة تقديرية لشحن الرصيد (مبنية على مطابقة رقمية من سكرين شوت مرجعي من
# تطبيق SAS PAY الأصلي: مبلغ 230 جنيه ظهر بسعر نهائي 237 جنيه، يعني ~3%
# (230 × 1.03 = 236.9 ≈ 237)) - مش من endpoint مؤكد، وشحن الرصيد نفسه لسه
# مفيش بوابة دفع حقيقية متصلة بيه أصلاً (راجع chargeModal). لو لقينا الرقم
# الدقيق من مصدر تاني، حدّثه هنا.
ESTIMATED_CHARGE_FEE_PERCENT = 3
