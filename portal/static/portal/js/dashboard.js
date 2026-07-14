/**
 * dashboard.js
 * ---------------------------------------------------------------------
 * منطق واجهة صفحة الحساب.
 *
 * "الدفع من رصيد الحساب" (تفعيل / تمديد) متصل فعلياً بالباك اند
 * (/api/activate/ و /api/extend/ اللي بينادوا على SAS4Client). باقي وسائل
 * الدفع (فورى/محفظة/بطاقة) لسه demo بس لحد ما تتوصل ببوابة دفع حقيقية.
 * ---------------------------------------------------------------------
 */
(function () {
    'use strict';

    const WALLET_TRANSFER_TYPES = [
        'vodafone_cash', 'orange_cash', 'etisalat_cash', 'other_wallet', 'instapay'
    ];

    document.addEventListener('DOMContentLoaded', function () {
        setupBalancePayment();
        setupPaymentTriggers();
        setupPayForm();
        setupChangeProfileForm();
        setupExtendSelection();
        setupChargeCardForm();
        setupChargeFeePreview();
    });

    const postJSON = window.spFetchJSON;

    /**
     * الدفع المباشر من رصيد الحساب (تفعيل الباقة الحالية أو تمديدها) -
     * بيفتح confirm بس زي التصميم الأصلي، من غير ما يفتح مودال بيانات إضافية.
     */
    function setupBalancePayment() {
        document.querySelectorAll('.js-balance-pay').forEach((el) => {
            el.addEventListener('click', function () {
                const processType = el.getAttribute('data-process-type') || 'activate';
                const amount = el.getAttribute('data-amount');
                confirmAndPayFromBalance(processType, amount, null);
            });
        });
    }

    function confirmAndPayFromBalance(processType, amount, extensionId) {
        const msg = processType === 'extend'
            ? `سيتم تمديد الباقة و خصم ${amount} جنيه من رصيد حسابك`
            : `سيتم تفعيل الباقة الحالية و خصم ${amount} جنيه من رصيد حسابك`;

        function runPaymentRequest() {
            const url = processType === 'extend' ? '/api/extend/' : '/api/activate/';
            // profile_id هو الاسم الصح المؤكد من السيرفر (اكتشاف 2026-07-12) -
            // مش extension_id زي ما كنا مخمنين قبل كده.
            const body = processType === 'extend' ? { profile_id: extensionId } : {};

            postJSON(url, body)
                .then(({ data }) => {
                    if (data.ok) {
                        if (window.swal) {
                            swal({ title: 'تمت العملية بنجاح', text: 'جارى تحديث بيانات حسابك ...', type: 'success', showConfirmButton: false });
                        } else {
                            alert('تمت العملية بنجاح - جارى تحديث بيانات حسابك ...');
                        }
                        setTimeout(() => window.location.reload(), 1200);
                    } else {
                        const errMsg = data.error || 'حاول تاني كمان شوية';
                        if (window.swal) swal('حصلت مشكلة', errMsg, 'error');
                        else alert('حصلت مشكلة: ' + errMsg);
                    }
                })
                .catch((err) => {
                    console.error('activate/extend failed:', err);
                    const errMsg = err.message || 'تعذر الاتصال بالسيرفر';
                    if (window.swal) swal('حصلت مشكلة', errMsg, 'error');
                    else alert('حصلت مشكلة: ' + errMsg);
                });
        }

        // لو مكتبة SweetAlert مش متحملة لأي سبب (مشكلة شبكة/CDN)، بنستخدم
        // confirm() العادية بدل ما الزرار يفضل ماعملش حاجة من غير أي رسالة.
        if (!window.swal) {
            console.warn('SweetAlert (window.swal) not loaded - falling back to native confirm(). Check that the CDN script in base.html loaded correctly.');
            if (window.confirm(msg)) runPaymentRequest();
            return;
        }

        // ملحوظة مهمة: مكتبة SweetAlert اللي محمّلة من الـ CDN (نسخة 2.1.2)
        // شالت صيغة الاستدعاء القديمة swal(options, callback) - لو استخدمتها
        // بترمي Exception فوراً (Uncaught SweetAlert: Unexpected 2nd argument)
        // من غير ما تفتح أي نافذة خالص، وده كان السبب الحقيقي وراء "زرار دفع
        // من رصيدي مش بيعمل حاجة". الصيغة الصح دلوقتي هي Promise: swal(options)
        // بترجع .then(value) - true لو ضغط تأكيد، false/null لو إلغاء.
        swal({
            title: 'هل انت متأكد',
            text: msg,
            type: 'warning',
            showCancelButton: true,
            confirmButtonClass: 'btn-success',
            confirmButtonText: 'نعم, قم بالتفعيل',
            closeOnConfirm: true,
        }).then((confirmed) => {
            if (!confirmed) return;
            runPaymentRequest();
        }).catch((err) => {
            console.error('SweetAlert confirm dialog failed:', err);
            if (window.confirm(msg)) runPaymentRequest();
        });
    }

    /**
     * أي زرار/بوكس عليه data-process-type + data-payment-type (وسائل الدفع
     * التجريبية) بيملأ الحقول المخفية في payModal ويظهر/يخفي حقل "رقم هاتف
     * المحفظة" حسب نوع وسيلة الدفع.
     */
    function setupPaymentTriggers() {
        document.querySelectorAll('[data-payment-type]').forEach((el) => {
            el.addEventListener('click', function () {
                const processType = el.getAttribute('data-process-type');
                const paymentType = el.getAttribute('data-payment-type');

                document.getElementById('pay_process_type').value = processType || '';
                document.getElementById('pay_payment_type').value = paymentType || '';

                const walletBlock = document.getElementById('walletFieldsBlock');
                const needsWalletPhone = WALLET_TRANSFER_TYPES.includes(paymentType);
                walletBlock.classList.toggle('d-none', !needsWalletPhone);
                document.getElementById('wallet_phone').required = needsWalletPhone;
            });
        });
    }

    /** تأكيد بيانات وسائل الدفع التجريبية (فورى/محفظة/بطاقة) - demo فقط */
    function setupPayForm() {
        const form = document.getElementById('payForm');
        if (!form) return;

        form.addEventListener('submit', function (e) {
            e.preventDefault();
            togglePayLoader(true);
            setTimeout(() => {
                togglePayLoader(false);
                bootstrap.Modal.getOrCreateInstance(document.getElementById('payModal')).hide();
                if (window.swal) {
                    swal('لسه تجريبي', 'وسيلة الدفع دي لسه مش متصلة ببوابة دفع حقيقية.', 'info');
                }
            }, 600);
        });
    }

    function togglePayLoader(show) {
        document.getElementById('pay-modal-form-wrapper').classList.toggle('d-none', show);
        document.getElementById('payLoader').classList.toggle('d-none', !show);
    }

    /** تغيير الباقة - User API (change_profile_customer) - راجع views.py */
    function setupChangeProfileForm() {
        const form = document.getElementById('changeProfileForm');
        if (!form) return;
        form.addEventListener('submit', function (e) {
            e.preventDefault();
            const select = document.getElementById('new_profile');
            const newProfileId = select.value;
            if (!newProfileId) return;
            const selectedOption = select.options[select.selectedIndex];
            const newProfileName = selectedOption ? selectedOption.text : '';

            function runChangeRequest() {
                postJSON('/api/change-profile/', { new_profile_id: newProfileId })
                    .then(({ data }) => {
                        if (data.ok) {
                            if (window.swal) {
                                swal({ title: 'تم تغيير الباقة', text: 'جارى تحديث بيانات حسابك ...', type: 'success', showConfirmButton: false });
                            } else {
                                alert('تم تغيير الباقة - جارى تحديث بيانات حسابك ...');
                            }
                            setTimeout(() => window.location.reload(), 1200);
                        } else {
                            const errMsg = data.error || 'حاول تاني كمان شوية';
                            if (window.swal) swal('تعذر تغيير الباقة', errMsg, 'error');
                            else alert('تعذر تغيير الباقة: ' + errMsg);
                        }
                    })
                    .catch((err) => {
                        console.error('change-profile failed:', err);
                        const errMsg = err.message || 'تعذر الاتصال بالسيرفر';
                        if (window.swal) swal('حصلت مشكلة', errMsg, 'error');
                        else alert('حصلت مشكلة: ' + errMsg);
                    });
            }

            const msg = `هيتم تحويلك للباقة "${newProfileName}"`;
            if (!window.swal) {
                if (window.confirm(msg)) runChangeRequest();
                return;
            }
            swal({
                title: 'هل انت متأكد',
                text: msg,
                type: 'warning',
                showCancelButton: true,
                confirmButtonClass: 'btn-success',
                confirmButtonText: 'نعم, غيّر الباقة',
                closeOnConfirm: true,
            }).then((confirmed) => {
                if (!confirmed) return;
                runChangeRequest();
            }).catch((err) => {
                console.error('SweetAlert confirm dialog failed:', err);
                if (window.confirm(msg)) runChangeRequest();
            });
        });
    }

    /**
     * الباقات الاضافية / تمديد الباقة - لما تختار باقة من القايمة المنسدلة،
     * بيظهر ملخص السعر (شامل الضريبة) + شبكة وسائل الدفع (زي مودال التفعيل
     * بالظبط) - رصيد الحساب هو الوحيد الشغال فعلياً، الباقي تجريبي.
     */
    function setupExtendSelection() {
        const select = document.getElementById('extension_id');
        if (!select) return;

        const summary = document.getElementById('extendPaymentSummary');
        const nameEl = document.getElementById('extendSummaryName');
        const totalEl = document.getElementById('extendSummaryTotal');
        const balanceBox = document.querySelector('.js-balance-pay-extend');
        const taxPriceEls = document.querySelectorAll('.extend-price-with-tax');
        const basePriceEls = document.querySelectorAll('.extend-price-base');
        const TAX_PERCENT = 2.5;

        select.addEventListener('change', function () {
            const option = select.options[select.selectedIndex];
            if (!option || !option.value) {
                if (summary) summary.classList.add('d-none');
                return;
            }

            const price = parseFloat(option.getAttribute('data-price')) || 0;
            const name = option.getAttribute('data-name') || option.textContent;
            const withTax = Math.round(price * (1 + TAX_PERCENT / 100) * 100) / 100;

            if (nameEl) nameEl.textContent = name;
            if (totalEl) totalEl.textContent = withTax + ' جنيه';
            taxPriceEls.forEach((el) => { el.textContent = 'دفع ' + withTax + ' جنيه'; });
            basePriceEls.forEach((el) => { el.textContent = 'دفع ' + price + ' جنيه'; });

            if (balanceBox) {
                balanceBox.setAttribute('data-amount', price);
                balanceBox.setAttribute('data-extension-id', option.value);
            }

            if (summary) summary.classList.remove('d-none');
        });

        if (balanceBox) {
            balanceBox.addEventListener('click', function () {
                // أي مسار غلط هنا كان بيرجع صامت من غير أي رسالة - دلوقتي كل
                // حالة بتسجل في الـ Console أو بتبين رسالة واضحة للمستخدم.
                try {
                    const amount = balanceBox.getAttribute('data-amount');
                    const extensionId = balanceBox.getAttribute('data-extension-id');
                    if (!extensionId) {
                        console.warn('دوست "دفع من رصيدي" بس لسه ماخترتش باقة اضافية من القائمة.');
                        alert('اختار الباقة الاضافية من القائمة الأول');
                        return;
                    }
                    const modalEl = document.getElementById('extendModal');
                    if (modalEl && window.bootstrap) {
                        bootstrap.Modal.getOrCreateInstance(modalEl).hide();
                    }
                    confirmAndPayFromBalance('extend', amount, extensionId);
                } catch (err) {
                    console.error('extend balance-pay click failed:', err);
                    alert('حصل خطأ غير متوقع: ' + err.message);
                }
            });
        }
    }

    /** شحن بكارت مسبق الدفع - demo فقط (مفيش endpoint موثق لسه) */
    function setupChargeCardForm() {
        const form = document.getElementById('chargeCardForm');
        if (!form) return;
        form.addEventListener('submit', function (e) {
            e.preventDefault();
            if (window.swal) swal('لسه تجريبي', 'شحن الكارت لسه مش متصل بأي endpoint حقيقي.', 'info');
        });
    }

    /**
     * معاينة سعر شحن الرصيد شامل العمولة التقديرية - بتتحدث لحظياً وانت
     * بتكتب المبلغ (زي التصميم الأصلي). العمولة نفسها مش من endpoint مؤكد
     * (راجع ESTIMATED_CHARGE_FEE_PERCENT في known_data.py) لأن شحن الرصيد
     * لسه من غير بوابة دفع حقيقية متصلة أصلاً.
     */
    function setupChargeFeePreview() {
        const amountInput = document.getElementById('amount');
        if (!amountInput) return;

        const feePercent = parseFloat(amountInput.getAttribute('data-fee-percent')) || 0;
        const totalWalletEl = document.querySelector('.charge-total-wallet');
        const totalFawryEl = document.querySelector('.charge-total-fawry');
        const totalCardEl = document.querySelector('.charge-total-card');
        const priceWalletEls = document.querySelectorAll('.charge-price-wallet');
        const priceFawryEls = document.querySelectorAll('.charge-price-fawry');
        const priceCardEls = document.querySelectorAll('.charge-price-card');

        function recalc() {
            const amount = parseFloat(amountInput.value) || 0;
            const total = Math.round(amount * (1 + feePercent / 100));
            if (totalWalletEl) totalWalletEl.textContent = total + ' جنيه';
            if (totalFawryEl) totalFawryEl.textContent = total + ' جنيه';
            if (totalCardEl) totalCardEl.textContent = total + ' جنيه';
            priceWalletEls.forEach((el) => { el.textContent = 'دفع ' + total + ' جنيه'; });
            priceFawryEls.forEach((el) => { el.textContent = 'دفع ' + total + ' جنيه'; });
            priceCardEls.forEach((el) => { el.textContent = 'دفع ' + total + ' جنيه'; });
        }

        amountInput.addEventListener('input', recalc);
        recalc();
    }
})();
