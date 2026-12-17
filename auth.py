import hashlib
import hmac

from werkzeug.security import check_password_hash, generate_password_hash

from database import get_db

_DUMMY = generate_password_hash('timing-protection-dummy')


def hash_password(pw):
    return generate_password_hash(pw)


def _legacy(h):
    return bool(h) and len(h) == 64 and all(c in '0123456789abcdef' for c in h)


def check_password(stored, pw):
    if not stored:
        return False
    if _legacy(stored):                      # old unsalted SHA-256
        return hmac.compare_digest(hashlib.sha256(pw.encode()).hexdigest(), stored)
    try:
        return check_password_hash(stored, pw)
    except Exception:
        return False


def verify_user(identifier, password):
    """Returns (user, status). status: ok | bad | unverified | pending | rejected | suspended | disabled"""
    ident = (identifier or '').strip().lower()
    c = get_db()
    u = c.execute('''
        SELECT u.*, b.name AS business_name, b.status AS business_status,
               br.name AS branch_name
        FROM users u
        LEFT JOIN businesses b ON u.business_id=b.id
        LEFT JOIN branches br ON u.branch_id=br.id
        WHERE LOWER(u.username)=? OR LOWER(u.email)=? LIMIT 1
    ''', (ident, ident)).fetchone()
    if not u:
        check_password_hash(_DUMMY, password)          # same timing as a real check
        c.close()
        return None, 'bad'
    if not check_password(u['password'], password):
        c.close()
        return None, 'bad'
    if _legacy(u['password']):                          # upgrade the old hash
        c.execute('UPDATE users SET password=? WHERE id=?', (hash_password(password), u['id']))
        c.commit()
    c.close()
    if not u['email_verified']:
        return u, 'unverified'
    if u['approval'] == 'pending':
        return u, 'pending'
    if u['approval'] == 'rejected':
        return u, 'rejected'
    if u['business_status'] == 'suspended' and not u['is_super']:
        return u, 'suspended'
    if not u['active']:
        return u, 'disabled'
    return u, 'ok'


def log_action(user_id, username, action):
    c = get_db()
    c.execute('INSERT INTO login_logs (user_id, username, action) VALUES (?,?,?)',
              (user_id, username, action))
    c.commit()
    c.close()