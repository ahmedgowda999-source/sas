"""
تشفير متوافق مع OpenSSL/CryptoJS (صيغة "Salted__") المستخدم في Admin API بتاع SAS4.

المصدر: توثيق SAS4_API_Documentation.md (قسم 2.2):
    - الخوارزمية: AES-256-CBC
    - الصيغة: base64(b"Salted__" + salt(8 bytes) + ciphertext) — نفس صيغة
      `openssl enc -aes-256-cbc -md md5 -base64` القديمة (deprecated لكنها لسه
      المستخدمة فعلياً من السيرفر).
    - اشتقاق المفتاح والـ IV: OpenSSL EVP_BytesToKey بخوارزمية MD5 التكرارية
      (بالظبط زي اللي CryptoJS بيعمله افتراضياً لو مديته passphrase نصي بدل
      مفتاح خام).

تم التأكد من صحة التطبيق ده عن طريق round-trip test فعلي مع `openssl enc`:
encrypt هنا -> فك تشفيرها بـ openssl CLI طلعت مطابقة، والعكس كمان صح.

ملحوظة: بيستخدم تطبيق AES بايثون خالص (_aes_pure.py) بدل مكتبة `cryptography`
لأن الأخيرة محتاجة عجلة مبنية مسبقاً/Rust toolchain مش متوفرين في كل بيئات
بايثون (زي بيئة MSYS2/mingw64). تم عمل مقارنة مباشرة بين الاتنين للتأكد إن
الناتج مطابق 100% قبل الاستغناء عن `cryptography`.
"""

import base64
import hashlib
import os

from . import _aes_pure

SALT_HEADER = b"Salted__"
SALT_LEN = 8
KEY_LEN = 32  # AES-256
IV_LEN = 16
BLOCK_SIZE = 16


class SAS4CryptoError(Exception):
    """أي خطأ في التشفير/فك التشفير الخاص بـ SAS4."""


def _evp_bytes_to_key(password: bytes, salt: bytes, key_len: int = KEY_LEN, iv_len: int = IV_LEN):
    """اشتقاق (key, iv) بنفس طريقة OpenSSL EVP_BytesToKey (MD5)."""
    derived = b""
    block = b""
    while len(derived) < key_len + iv_len:
        block = hashlib.md5(block + password + salt).digest()
        derived += block
    return derived[:key_len], derived[key_len:key_len + iv_len]


def _pkcs7_pad(data: bytes, block_size: int = BLOCK_SIZE) -> bytes:
    pad_len = block_size - (len(data) % block_size)
    return data + bytes([pad_len]) * pad_len


def _pkcs7_unpad(data: bytes) -> bytes:
    if not data:
        raise SAS4CryptoError("لا يمكن فك تبطين بيانات فارغة")
    pad_len = data[-1]
    if pad_len < 1 or pad_len > BLOCK_SIZE or pad_len > len(data):
        raise SAS4CryptoError("padding غير صحيح - المفتاح غالباً غلط")
    return data[:-pad_len]


def encrypt(plaintext: str, passphrase: str) -> str:
    """
    بتاخد نص (عادة JSON.dumps لديكشنري) وترجع نفس القيمة اللي المفروض تتبعت
    في حقل `payload` للـ SAS4 Admin API.
    """
    salt = os.urandom(SALT_LEN)
    key, iv = _evp_bytes_to_key(passphrase.encode("utf-8"), salt)
    padded = _pkcs7_pad(plaintext.encode("utf-8"))
    ciphertext = _aes_pure.cbc_encrypt(key, iv, padded)
    return base64.b64encode(SALT_HEADER + salt + ciphertext).decode("ascii")


def decrypt(b64_payload: str, passphrase: str) -> str:
    """عكس encrypt() - مفيدة أساساً في الاختبار / تشخيص ردود غير متوقعة."""
    try:
        raw = base64.b64decode(b64_payload)
    except Exception as exc:  # noqa: BLE001
        raise SAS4CryptoError(f"base64 غير صالح: {exc}") from exc

    if raw[:SALT_LEN] != SALT_HEADER:
        raise SAS4CryptoError('الداتا مش بصيغة "Salted__" المتوقعة')

    salt = raw[SALT_LEN:SALT_LEN + 8]
    ciphertext = raw[SALT_LEN + 8:]
    key, iv = _evp_bytes_to_key(passphrase.encode("utf-8"), salt)
    padded = _aes_pure.cbc_decrypt(key, iv, ciphertext)
    return _pkcs7_unpad(padded).decode("utf-8")
