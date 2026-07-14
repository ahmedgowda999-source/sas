/**
 * login.js
 * ---------------------------------------------------------------------
 * منطق واجهة صفحة تسجيل الدخول. خطوة "كود الشركة" شكلية بس (احنا الشركة
 * نفسها، مفيش endpoint للتحقق من ترخيص على السيرفر بتاعنا). خطوة الدخول
 * برقم الهاتف متصلة فعلياً بـ /api/login-by-phone/ اللي بيدور على العميل
 * في SAS4 (index/user) عن طريق SAS4Client.
 * ---------------------------------------------------------------------
 */
(function () {
    'use strict';

    document.addEventListener('DOMContentLoaded', function () {
        setupStepProgress();
        setupLicenseForm();
        setupLoginTypeSelection();
        setupPhoneLoginForm();
    });

    /** تحديث شريط التقدم (progress) و تلوين الخطوات المنجزة */
    function setupStepProgress() {
        const stepButtons = document.querySelectorAll('.step-button');
        const progress = document.querySelector('#progress');
        if (!stepButtons.length || !progress) return;

        stepButtons.forEach((button, index) => {
            button.addEventListener('click', () => {
                if (button.disabled) return;
                progress.setAttribute('value', (index * 100) / (stepButtons.length - 1));
                stepButtons.forEach((item, i) => {
                    item.classList.toggle('done', index > i);
                });
            });
        });
    }

    /** الخطوة 1: كود الشركة - شكلية، مفيش تحقق حقيقي حالياً */
    function setupLicenseForm() {
        const form = document.getElementById('licenseForm');
        if (!form) return;

        form.addEventListener('submit', function (e) {
            e.preventDefault();
            document.getElementById('step2').click();
        });
    }

    /** الخطوة 2: اختيار نوع الدخول (حاليا: دخول برقم الهاتف فقط) */
    function setupLoginTypeSelection() {
        const btn = document.getElementById('loginByPhoneBtn');
        if (!btn) return;

        btn.addEventListener('click', function () {
            const step3 = document.getElementById('step3');
            step3.disabled = false;
            step3.classList.remove('disabled');
            step3.click();
        });
    }

    /** الخطوة 3: تسجيل الدخول برقم الهاتف - متصلة بالباك اند فعلياً */
    function setupPhoneLoginForm() {
        const form = document.getElementById('phoneLoginForm');
        if (!form) return;

        form.addEventListener('submit', function (e) {
            e.preventDefault();
            const phone = document.getElementById('phone').value.trim();
            if (!phone) return;

            const submitBtn = form.querySelector('button[type="submit"]');
            if (submitBtn) submitBtn.disabled = true;

            window.spFetchJSON('/api/login-by-phone/', { phone: phone })
                .then(({ data }) => {
                    if (data.ok) {
                        if (window.swal) {
                            swal({
                                title: 'لحظات من فضلك',
                                text: 'جارى تحويلك الى صفحة حسابك ....',
                                showCancelButton: false,
                                showConfirmButton: false,
                            });
                        }
                        setTimeout(() => { window.location.href = data.redirect || '/dashboard/'; }, 400);
                    } else {
                        if (submitBtn) submitBtn.disabled = false;
                        if (window.swal) swal('حدث خطأ ما', data.error || 'حاول تاني', 'warning');
                    }
                })
                .catch((err) => {
                    if (submitBtn) submitBtn.disabled = false;
                    console.error('login-by-phone failed:', err);
                    if (window.swal) swal('حدث خطأ ما', err.message || 'تعذر الاتصال بالسيرفر', 'warning');
                });
        });
    }
})();
