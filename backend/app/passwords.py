"""本機密碼：scrypt 雜湊（標準函式庫），密碼本身不保存、不寫入稽核。"""
import hashlib, hmac, re, secrets
from .errors import err

N, R, P = 2 ** 14, 8, 1
MAX_FAILS, LOCK_MINUTES = 5, 15


def hash_pw(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=N, r=R, p=P)
    return f'scrypt${N}${R}${P}${salt.hex()}${h.hex()}'


def verify_pw(pw: str, stored: str | None) -> bool:
    try:
        _, n, r, p, salt, h = (stored or '').split('$')
        got = hashlib.scrypt((pw or '').encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p))
        return hmac.compare_digest(got.hex(), h)
    except ValueError:
        return False


def check_policy(pw: str | None):
    if not pw or len(pw) < 8 or not re.search(r'[A-Za-z]', pw) or not re.search(r'\d', pw):
        raise err(400, 'weak_password', '密碼至少 8 個字元，且要同時有英文字母與數字')
