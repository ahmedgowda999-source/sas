"""
Django settings for iconnect_portal project.
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# تحميل ملف .env لو موجود (اختياري - أسهل لإدارة الأسرار محلياً بدل ما تتكتب
# مباشرة هنا). لو مكتبة python-dotenv مش متثبتة، بيكمل عادي على os.environ.
try:
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / '.env')
except ImportError:
    pass

# -----------------------------------------------------------------------
# SECURITY
# -----------------------------------------------------------------------
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', 'django-insecure-CHANGE-ME-BEFORE-PRODUCTION')

DEBUG = True

ALLOWED_HOSTS = ['*']

# -----------------------------------------------------------------------
# APPS
# -----------------------------------------------------------------------
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    'portal',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'iconnect_portal.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'iconnect_portal.wsgi.application'

# -----------------------------------------------------------------------
# DATABASE (SQLite هيتغير لاحقاً وقت شغل الباك اند فعلياً)
# -----------------------------------------------------------------------
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# -----------------------------------------------------------------------
# LOCALIZATION - عربي / RTL
# -----------------------------------------------------------------------
LANGUAGE_CODE = 'ar'
TIME_ZONE = 'Africa/Cairo'
USE_I18N = True
USE_TZ = True

# -----------------------------------------------------------------------
# STATIC & MEDIA
# -----------------------------------------------------------------------
STATIC_URL = 'static/'
# ملحوظة: مفيش STATICFILES_DIRS يدوي هنا لان ملفات الـ static موجودة جوه
# portal/static/ فبتتكتشف تلقائي عن طريق AppDirectoriesFinder (App_DIRS=True)
STATIC_ROOT = BASE_DIR / 'staticfiles'

MEDIA_URL = 'media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# -----------------------------------------------------------------------
# كاش بسيط في الذاكرة - مستخدم لتخزين توكن مدير SAS4 وصفحات المستخدمين
# (راجع portal/sas4/client.py). لو المشروع اتشغل على أكتر من process/server
# لازم يتغير لـ Redis/Memcached بدل LocMemCache.
# -----------------------------------------------------------------------
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
    }
}

# -----------------------------------------------------------------------
# SAS4 Admin API integration
# لازم تتحط القيم دي في ملف .env (راجع .env.example) - متكتبش باسورد
# المدير هنا مباشرة في الكود.
#
# ⚠️ مؤقتاً (مرحلة التجارب): الـ default هنا بيشاور على سيرفر SAS4 التجريبي
# (192.168.211.211) مش سيرفر الإنتاج (41.33.60.43)، بناء على طلب صريح إننا
# منلمسش الإنتاج خالص لحد ما نخلص كل التجارب. لازم يترجع لـ 41.33.60.43 (أو
# يتشال الـ default خالص) قبل أي نشر حقيقي.
# -----------------------------------------------------------------------
SAS4_BASE_URL = os.environ.get('SAS4_BASE_URL', 'http://192.168.211.211')
SAS4_AES_KEY = os.environ.get('SAS4_AES_KEY', 'abcdefghijuklmno0123456789012345')
SAS4_MANAGER_USERNAME = os.environ.get('SAS4_MANAGER_USERNAME', '')
SAS4_MANAGER_PASSWORD = os.environ.get('SAS4_MANAGER_PASSWORD', '')
SAS4_REQUEST_TIMEOUT = int(os.environ.get('SAS4_REQUEST_TIMEOUT', '15'))
SAS4_LICENSE_ID = os.environ.get('SAS4_LICENSE_ID', '7578')

# -----------------------------------------------------------------------
# Logging - عشان نقدر نشوف تفاصيل عملية البحث عن المستخدم في index/user
# (كام صفحة اتفحصت، لقينا حساب ولا لأ...) في الترمينال بتاع runserver.
# من غير الإعداد ده، logger.info() ماكانتش هتظهر خالص (المستوى الافتراضي
# WARNING بس).
# -----------------------------------------------------------------------
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
        },
    },
    'loggers': {
        'portal': {
            'handlers': ['console'],
            'level': 'INFO',
            'propagate': False,
        },
    },
}
