/**
 * common.js
 * ---------------------------------------------------------------------
 * أدوات مشتركة بين login.js و dashboard.js.
 *
 * spFetchJSON بتقرا الـ response كـ نص أول حاجة، وتحاول تحولها JSON. لو
 * فشلت (يعني السيرفر رجّع HTML - زي صفحة 500 debug أو 403 CSRF - بدل JSON)
 * بترجع رسالة واضحة فيها الـ HTTP status وأول جزء من الرد، بدل ما تفضل
 * رسالة عامة غامضة "تعذر الاتصال بالسيرفر".
 * ---------------------------------------------------------------------
 */
window.spGetCsrfToken = function () {
    const match = document.cookie.match(/csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : '';
};

window.spFetchJSON = function (url, body) {
    return fetch(url, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': window.spGetCsrfToken(),
        },
        body: JSON.stringify(body || {}),
    })
        .then((resp) =>
            resp.text().then((text) => {
                let data;
                try {
                    data = text ? JSON.parse(text) : {};
                } catch (parseErr) {
                    const snippet = text ? text.replace(/\s+/g, ' ').slice(0, 200) : '(رد فاضي)';
                    const err = new Error(
                        `السيرفر رجّع رد مش JSON (HTTP ${resp.status}): ${snippet}`
                    );
                    err.httpStatus = resp.status;
                    err.rawText = text;
                    throw err;
                }
                return { status: resp.status, data };
            })
        );
};
