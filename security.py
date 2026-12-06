import hashlib
import hmac
import re
import secrets
import threading
import time
from collections import defaultdict, deque

from flask import request

import config

_lock = threading.Lock()
_hits = defaultdict(deque)
BAD_CHARS = re.compile(r'[<>]')
EMAIL_RE = re.compile(r'^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$')
COMMON = {'password', '12345678', '123456789', 'qwerty123', 'admin123', 'password1',
          '11111111', 'iloveyou', 'abc12345', 'welcome1', 'letmein1'}


def _prune(q, now, seconds):
    while q and now - q[0] > seconds:
        q.popleft()


def rate_hit(key, limit, seconds):
    """Record an attempt. Returns False once the limit is passed."""
    now = time.time()
    with _lock:
        if len(_hits) > 20000:
            for k in [k for k, q in _hits.items() if not q or now - q[-1] > 3600]:
                _hits.pop(k, None)
        q = _hits[key]
        _prune(q, now, seconds)
        q.append(now)
        return len(q) <= limit


def rate_over(key, limit, seconds):
    now = time.time()
    with _lock:
        q = _hits[key]
        _prune(q, now, seconds)
        return len(q) >= limit


def rate_clear(key):
    with _lock:
        _hits.pop(key, None)


def client_ip():
    return request.remote_addr or 'unknown'


def password_problem(pw, *personal):
    if len(pw) < 8:
        return 'Password must be at least 8 characters.'
    if len(pw) > 128:
        return 'Password is too long.'
    if not re.search(r'[A-Za-z]', pw) or not re.search(r'\d', pw):
        return 'Password needs at least one letter and one number.'
    if pw.lower() in COMMON:
        return 'That password is too common. Choose another one.'
    for p in personal:
        if p and len(p) >= 4 and p.lower() in pw.lower():
            return 'Password must not contain your name, username or email.'
    return None


def valid_email(e):
    return len(e) <= 190 and bool(EMAIL_RE.match(e))


def normalize_phone(p):
    p = re.sub(r'[\s\-().]', '', p or '')
    return p if re.fullmatch(r'\+?\d{7,15}', p) else None


def clean_text(s, maxlen):
    return ' '.join((s or '').split())[:maxlen]


def new_code():
    return f'{secrets.randbelow(1000000):06d}'


def code_hash(secret, email, purpose, code):
    return hmac.new(str(secret).encode(), f'{email}|{purpose}|{code}'.encode(),
                    hashlib.sha256).hexdigest()


def security_headers(resp):
    h = resp.headers
    h['X-Content-Type-Options'] = 'nosniff'
    h['X-Frame-Options'] = 'DENY'
    h['Referrer-Policy'] = 'same-origin'
    h['Permissions-Policy'] = 'geolocation=(), microphone=(), camera=(), payment=()'
    h['Content-Security-Policy'] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
    if config.IS_PRODUCTION:
        h['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
    if request.endpoint != 'static':
        h['Cache-Control'] = 'no-store'
    return resp