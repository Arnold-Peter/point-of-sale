import hashlib
import io
import os
import random
import re
import secrets
import string
import time
import hmac
import datetime as dt
from datetime import datetime as _datetime, timezone, timedelta
from urllib.parse import urlparse

from flask import (Flask, render_template, request, redirect, url_for, session,
                   jsonify, flash, send_file, g)
from werkzeug.middleware.proxy_fix import ProxyFix

import config
from database import init_db, get_db, release_request_connections
from migrations import run_migrations
from auth import verify_user, check_password, hash_password, log_action
from security import (rate_hit, rate_over, rate_clear, client_ip, password_problem,
                      valid_email, normalize_phone, clean_text, new_code, code_hash,
                      security_headers, BAD_CHARS)
from mailer import send_email, code_email

EAT = timezone(timedelta(hours=3))          # Tanzania time


class datetime(_datetime):
    @classmethod
    def now(cls, tz=None):
        if tz is None:
            return super().now(EAT).replace(tzinfo=None)
        return super().now(tz)


def _secret():
    """Keeps sign-ins alive across restarts even if SECRET_KEY was forgotten on Render."""
    if config.SECRET_KEY:
        return config.SECRET_KEY
    pw = getattr(config, 'MYSQL_PASSWORD', '')
    if config.IS_PRODUCTION and pw:
        print('WARNING: SECRET_KEY is not set in Render -> Environment. Using a key derived from the '
              'database password so users stay signed in after restarts. Please set SECRET_KEY.')
        return hashlib.sha256(('noddy-session|' + config.MYSQL_HOST + config.MYSQL_USER + pw).encode()).hexdigest()
    print('WARNING: SECRET_KEY is not set. Using a temporary key: everyone is signed out on every restart.')
    return secrets.token_hex(32)


app = Flask(__name__)
app.config.update(
    SECRET_KEY=_secret(),
    SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=config.IS_PRODUCTION,
    MAX_CONTENT_LENGTH=1024 * 1024)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.jinja_env.filters['enumerate'] = enumerate
app.jinja_env.globals['enumerate'] = enumerate
app.teardown_appcontext(release_request_connections)

IDLE_SECONDS = 300
TOUCH_EVERY = 30
ACTIVE_SQL = (f"(s.logout_at IS NULL AND s.last_seen >= "
              f"DATE_SUB(NOW(), INTERVAL {IDLE_SECONDS} SECOND))")

ADD_REASONS = ('Supplier delivery', 'Customer return', 'Stock count correction', 'Other')
REMOVE_REASONS = ('Damaged', 'Expired', 'Theft or loss', 'Used in the shop', 'Stock count correction', 'Other')
MOVE_LABELS = {'opening': 'Opening stock', 'add': 'Stock added', 'remove': 'Stock removed', 'sale': 'Sale',
               'transfer_in': 'Transfer in', 'transfer_out': 'Transfer out', 'correction': 'Correction'}


def clock(value):
    try:
        return _datetime.strptime(value, '%Y-%m-%d %H:%M:%S').strftime('%I:%M:%S %p').lstrip('0')
    except (TypeError, ValueError):
        return '—'


app.jinja_env.filters['clock'] = clock


# ═══════════════════ helpers ═══════════════════
def db():
    if 'conn' not in g:
        g.conn = get_db()
    return g.conn


def _i(k):
    return int(session.get(k) or 0)


def bf(col='branch_id'):
    """Which branches the signed-in user may see. Owner = all branches of THEIR business."""
    if session.get('role') == 'admin':
        return f"AND {col} IN (SELECT id FROM branches WHERE business_id={_i('business_id')})"
    return f"AND {col}={_i('branch_id')}"


def ubf(a='u'):
    """Which staff accounts the signed-in user may see."""
    r = session.get('role')
    if r == 'admin':
        return f"AND {a}.business_id={_i('business_id')}"
    if r == 'manager':
        return f"AND {a}.branch_id={_i('branch_id')}"
    return f"AND {a}.id={_i('user_id')}"


def dr(col):
    return f"{col} >= ? AND {col} < DATE_ADD(?, INTERVAL 1 DAY)"


def mr(col):
    return f"{col} >= ? AND {col} < DATE_ADD(?, INTERVAL 1 MONTH)"


def fnum(name, default=0.0, lo=0.0, hi=1e12):
    raw = (request.form.get(name) or '').strip()
    v = float(raw) if raw else default
    if not (lo <= v <= hi):
        raise ValueError(name)
    return v


def inum(name, default=0, lo=0, hi=10**9):
    raw = (request.form.get(name) or '').strip()
    v = int(raw) if raw else default
    if not (lo <= v <= hi):
        raise ValueError(name)
    return v


def receipt_no():
    return f'RCP-{datetime.now().strftime("%Y%m%d")}-' + ''.join(
        random.choices(string.ascii_uppercase + string.digits, k=6))


def audit(action, detail=''):
    db().execute('INSERT INTO audit_log (user_id, business_id, action, detail, ip) VALUES (?,?,?,?,?)',
                 (session.get('user_id'), session.get('business_id'), action, detail[:250], client_ip()))
    db().commit()


def log_move(product_id, branch_id, mtype, change, after, reason='', note=''):
    """Writes one stock-history line. The caller commits, so it is saved together with the stock change."""
    db().execute('''INSERT INTO stock_movements (product_id, branch_id, user_id, movement_type,
                    qty_change, qty_after, reason, note) VALUES (?,?,?,?,?,?,?,?)''',
                 (product_id, branch_id, session.get('user_id'), mtype, change, after,
                  clean_text(reason, 40), clean_text(note, 255)))


def branch_list():
    return db().execute(f"SELECT * FROM branches b WHERE 1=1 {bf('b.id')} ORDER BY b.name").fetchall()


def dept_list():
    return db().execute(f"SELECT * FROM departments d WHERE 1=1 {bf('d.branch_id')} ORDER BY d.name").fetchall()


def cat_list():
    return db().execute(f'''SELECT c.* FROM categories c JOIN departments d ON c.department_id=d.id
                            WHERE 1=1 {bf('d.branch_id')} ORDER BY c.name''').fetchall()


def pnl(d1, d2):
    c = db()
    bs, be = bf('s.branch_id'), bf('branch_id')
    sr = c.execute(f'''SELECT COALESCE(SUM(s.total_amount),0) AS revenue, COUNT(*) AS transactions
                       FROM sales s WHERE {dr('s.created_at')} {bs}''', (d1, d2)).fetchone()
    cost = c.execute(f'''SELECT COALESCE(SUM(si.quantity*p.buying_price),0)
                         FROM sale_items si JOIN sales s ON si.sale_id=s.id
                         JOIN products p ON si.product_id=p.id
                         WHERE {dr('s.created_at')} {bs}''', (d1, d2)).fetchone()[0]
    exp = c.execute(f'''SELECT COALESCE(SUM(amount),0) FROM expenses
                        WHERE {dr('created_at')} {be}''', (d1, d2)).fetchone()[0]
    rev = sr['revenue']
    gross = rev - cost
    return {'revenue': rev, 'transactions': sr['transactions'], 'cost': cost,
            'gross_profit': gross, 'expenses': exp, 'net_profit': gross - exp,
            'margin': (gross / rev * 100) if rev > 0 else 0}


# ═══════════════════ sessions / activity ═══════════════════
def start_session(user):
    cur = db().execute('INSERT INTO user_sessions (user_id, branch_id) VALUES (?,?)',
                       (user['id'], user['branch_id']))
    db().commit()
    return cur.lastrowid


def end_session(sid, reason):
    if not sid:
        return
    if reason == 'timeout':
        db().execute("UPDATE user_sessions SET logout_at=last_seen, end_reason='timeout' "
                     "WHERE id=? AND logout_at IS NULL", (sid,))
    else:
        db().execute("UPDATE user_sessions SET logout_at=NOW(), last_seen=NOW(), "
                     "end_reason='logout' WHERE id=? AND logout_at IS NULL", (sid,))
    db().commit()


def touch_session(sid, uid):
    """Keeps 'last seen' fresh. False if the account/business was disabled or the session was revoked."""
    c = db()
    row = c.execute('''SELECT u.active, b.status AS bstatus,
                       (SELECT COUNT(*) FROM user_sessions WHERE id=? AND logout_at IS NULL) AS open_s
                       FROM users u LEFT JOIN businesses b ON u.business_id=b.id
                       WHERE u.id=?''', (sid or 0, uid)).fetchone()
    if (not row or not row['active'] or not row['open_s']
            or (row['bstatus'] == 'suspended' and not session.get('is_super'))):
        return False
    c.execute('UPDATE user_sessions SET last_seen=NOW() WHERE id=? AND logout_at IS NULL', (sid,))
    c.commit()
    return True


def online_users():
    return db().execute(f'''
        SELECT u.id, u.full_name, u.`role`, b.name AS branch_name,
               MIN(s.login_at) AS since, MAX(s.last_seen) AS last_seen
        FROM user_sessions s JOIN users u ON s.user_id=u.id
        LEFT JOIN branches b ON u.branch_id=b.id
        WHERE s.logout_at IS NULL
          AND s.last_seen >= DATE_SUB(NOW(), INTERVAL {IDLE_SECONDS} SECOND) {ubf('u')}
        GROUP BY u.id, u.full_name, u.`role`, b.name ORDER BY u.full_name''').fetchall()


def wants_json():
    return request.path.startswith('/api/') or request.path == '/pos/checkout' or request.is_json


def deny(msg, code=400):
    if wants_json():
        return jsonify({'success': False, 'message': msg}), code
    flash(msg, 'error')
    ref = urlparse(request.referrer or '')
    if ref.netloc == request.host and ref.path and ref.path != request.path:
        return redirect(ref.path)
    return redirect(url_for('dashboard' if 'user_id' in session else 'login'))


def force_logout(message, reason):
    end_session(session.get('sid'), reason)
    session.clear()
    session['notice'] = message
    if wants_json():
        return jsonify({'success': False, 'expired': True, 'message': message}), 401
    return redirect(url_for('login'))


# ═══════════════════ central security gate ═══════════════════
PUBLIC = {'login', 'signup', 'verify_email', 'verify_resend', 'forgot_password',
          'reset_password', 'logout', 'api_leave'}
CSRF_EXEMPT = {'api_leave'}
PASSIVE = {'api_online'}
SUPER_ONLY = {'platform', 'platform_status', 'platform_switch', 'platform_exit'}
OWNER = {'admin'}
MGR = {'admin', 'manager'}
ROLE_RULES = {
    **{e: OWNER for e in ('users', 'add_user', 'edit_user', 'change_password', 'delete_user',
                          'toggle_user', 'add_branch', 'delete_branch', 'set_salary',
                          'pay_salary', 'api_online')},
    **{e: MGR for e in ('reports', 'report_pdf', 'expenses', 'add_expense', 'delete_expense',
                        'mobile_money', 'add_mobile_money', 'delete_mobile_money', 'staff',
                        'staff_performance', 'branch_overview', 'add_department',
                        'delete_department', 'add_category', 'delete_category', 'add_product',
                        'edit_product', 'delete_product', 'adjust_stock', 'transfer_stock',
                        'stock_history')},
}
URL_GUARDS = {
    'delete_branch': ('branch', 'bid'), 'delete_department': ('department', 'did'),
    'delete_category': ('category', 'cid'), 'edit_product': ('product', 'pid'),
    'delete_product': ('product', 'pid'), 'adjust_stock': ('product', 'pid'),
    'customer_pay': ('customer', 'cid'), 'sale_detail': ('sale', 'sid'),
    'delete_expense': ('expense', 'eid'), 'delete_mobile_money': ('mm', 'mid'),
    'edit_user': ('user', 'uid'), 'change_password': ('user', 'uid'),
    'delete_user': ('user', 'uid'), 'toggle_user': ('user', 'uid'),
    'pay_salary': ('user', 'uid'),
}
FORM_REFS = {'branch_id': 'branch', 'from_branch': 'branch', 'to_branch': 'branch',
             'department_id': 'department', 'category_id': 'category',
             'product_id': 'product', 'customer_id': 'customer', 'user_id': 'user'}
OWN_SQL = {
    'branch': ("SELECT 1 FROM branches b WHERE b.id=? {}", 'b.id'),
    'department': ("SELECT 1 FROM departments d WHERE d.id=? {}", 'd.branch_id'),
    'category': ("SELECT 1 FROM categories c JOIN departments d ON c.department_id=d.id "
                 "WHERE c.id=? {}", 'd.branch_id'),
    'product': ("SELECT 1 FROM products p WHERE p.id=? {}", 'p.branch_id'),
    'customer': ("SELECT 1 FROM customers c WHERE c.id=? {}", 'c.branch_id'),
    'sale': ("SELECT 1 FROM sales s WHERE s.id=? {}", 's.branch_id'),
    'expense': ("SELECT 1 FROM expenses e WHERE e.id=? {}", 'e.branch_id'),
    'mm': ("SELECT 1 FROM mobile_money_transactions m WHERE m.id=? {}", 'm.branch_id'),
}


def owns(kind, oid):
    if kind == 'user':
        sql = f"SELECT 1 FROM users u WHERE u.id=? {ubf('u')}"
        if session.get('role') != 'admin':
            return False
    else:
        tpl, col = OWN_SQL[kind]
        sql = tpl.format(bf(col))
        if kind == 'sale' and session.get('role') == 'cashier':
            sql += f" AND s.user_id={_i('user_id')}"
    return db().execute(sql, (oid,)).fetchone() is not None


def csrf_token():
    if '_csrf' not in session:
        session['_csrf'] = secrets.token_urlsafe(32)
    return session['_csrf']


app.jinja_env.globals['csrf_token'] = csrf_token


@app.before_request
def gate():
    ep = request.endpoint
    if ep in (None, 'static'):
        return
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
        origin = request.headers.get('Origin')
        ref = request.headers.get('Referer')
        if origin and origin != 'null':
            if urlparse(origin).netloc != request.host:
                return deny('Blocked: request came from another site.', 403)
        elif ref and urlparse(ref).netloc != request.host:
            return deny('Blocked: request came from another site.', 403)
        if ep not in CSRF_EXEMPT:
            sent = request.form.get('csrf_token') or request.headers.get('X-CSRF-Token', '')
            exp = session.get('_csrf', '')
            if not exp or not hmac.compare_digest(sent.encode(), exp.encode()):
                return deny('Your page expired. Please refresh the page and try again.', 400)
        for k, v in request.form.items():                      # no HTML in any text field
            if 'password' not in k and k not in ('csrf_token', 'code') and BAD_CHARS.search(v):
                return deny('Please remove the characters < and > from what you typed.', 400)
        if request.is_json:
            body = request.get_json(silent=True) or {}
            if isinstance(body, dict) and BAD_CHARS.search(str(body.get('notes', ''))):
                return deny('Please remove the characters < and > from the notes.', 400)
    if ep in PUBLIC:
        return
    if 'user_id' not in session:
        if wants_json():
            return jsonify({'success': False, 'expired': True, 'message': 'Please sign in.'}), 401
        return redirect(url_for('login'))

    now = time.time()
    last = session.get('last_active', now)
    if now - last > IDLE_SECONDS:
        return force_logout('You were signed out after 5 minutes of inactivity. Please sign in again.', 'timeout')
    if ep not in PASSIVE:
        if now - last > 5:
            session['last_active'] = now
        if now - session.get('last_touch', 0) > TOUCH_EVERY:
            session['last_touch'] = now
            try:
                if not touch_session(session.get('sid'), session['user_id']):
                    return force_logout('Your session ended. Please sign in again.', 'logout')
            except Exception:
                pass
    if session.get('force_pw') and ep not in ('account', 'api_heartbeat'):
        return redirect(url_for('account'))
    if ep in SUPER_ONLY and not session.get('is_super'):
        return deny('Not allowed.', 403)
    if ep in ROLE_RULES and session.get('role') not in ROLE_RULES[ep]:
        return deny('You do not have permission to do that.', 403)
    if ep in URL_GUARDS:
        kind, arg = URL_GUARDS[ep]
        if not owns(kind, int(request.view_args[arg])):
            return deny('Record not found.', 404)
    if request.method == 'POST':
        for field, kind in FORM_REFS.items():
            val = (request.form.get(field) or '').strip()
            if val and (not val.isdigit() or not owns(kind, int(val))):
                return deny(f'The {kind} you selected is not available. It may have been removed, '
                            f'or it belongs to a branch you cannot use.', 403)


@app.after_request
def add_headers(resp):
    resp = security_headers(resp)
    resp.headers['Server'] = 'webserver'              # hides the server software and its version
    csp = resp.headers.get('Content-Security-Policy', '')
    if csp and 'object-src' not in csp:
        resp.headers['Content-Security-Policy'] = csp + "; object-src 'none'"
    return resp


@app.errorhandler(ValueError)
def bad_value(e):
    return deny('Please check the numbers you entered.', 400)


def _page(title, msg, code):
    return (f'<body style="font-family:Segoe UI,sans-serif;background:#0B1020;color:#E6E9F2;'
            f'text-align:center;padding:80px 20px"><h2>{title}</h2><p>{msg}</p>'
            f'<p><a style="color:#F59E0B" href="/">Go to the home page</a></p></body>'), code


@app.errorhandler(404)
def e404(e):
    return _page('Page not found', 'That page does not exist.', 404)


@app.errorhandler(405)
def e405(e):
    return _page('Not allowed', 'That action is not available here.', 405)


@app.errorhandler(413)
def e413(e):
    return _page('Too large', 'That request is too large.', 413)


@app.errorhandler(500)
def e500(e):
    return _page('Something went wrong', 'Please try again in a moment.', 500)


# ═══════════════════ one-time email codes ═══════════════════
def chash(email, purpose, code):
    return code_hash(app.secret_key, email, purpose, code)


def issue_code(email, purpose):
    c = db()
    c.execute('UPDATE auth_codes SET used=1 WHERE email=? AND purpose=? AND used=0', (email, purpose))
    code = new_code()
    c.execute('INSERT INTO auth_codes (email, purpose, code_hash, expires_at) '
              'VALUES (?,?,?,DATE_ADD(NOW(), INTERVAL 15 MINUTE))',
              (email, purpose, chash(email, purpose, code)))
    c.commit()
    return code


def check_code(email, purpose, code):
    c = db()
    row = c.execute('SELECT id, code_hash, attempts FROM auth_codes WHERE email=? AND purpose=? '
                    'AND used=0 AND expires_at > NOW() ORDER BY id DESC LIMIT 1',
                    (email, purpose)).fetchone()
    if not row:
        return False, 'That code has expired. Please request a new one.'
    if row['attempts'] >= 5:
        c.execute('UPDATE auth_codes SET used=1 WHERE id=?', (row['id'],))
        c.commit()
        return False, 'Too many wrong attempts. Please request a new code.'
    if hmac.compare_digest(row['code_hash'], chash(email, purpose, code)):
        c.execute('UPDATE auth_codes SET used=1 WHERE id=?', (row['id'],))
        c.commit()
        return True, ''
    c.execute('UPDATE auth_codes SET attempts=attempts+1 WHERE id=?', (row['id'],))
    c.commit()
    return False, 'That code is not correct.'


def mail_code(email, purpose, name):
    code = issue_code(email, purpose)
    subject, html, text = code_email(purpose, name, code)
    send_email(email, subject, html, text)


def mask(email):
    n, _, d = email.partition('@')
    return n[:2] + '***@' + d


# ═══════════════════ accounts: sign in / sign up / reset ═══════════════════
@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    note = session.pop('notice', None)
    if note:
        flash(note, 'error')
    if request.method == 'POST':
        ident = request.form.get('username', '').strip()[:190]
        pw = request.form.get('password', '')[:200]
        k_id, k_ip = f'login:id:{ident.lower()}', f'login:ip:{client_ip()}'
        if rate_over(k_id, 5, 900) or rate_over(k_ip, 30, 900):
            flash('Too many attempts. Please wait 15 minutes and try again.', 'error')
            return render_template('login.html')
        user, status = verify_user(ident, pw)
        if status == 'bad':
            rate_hit(k_id, 5, 900)
            rate_hit(k_ip, 30, 900)
            flash('Invalid username or password.', 'error')
        elif status == 'unverified':
            session['pending_email'] = user['email']
            if rate_hit(f'resend:{user["email"]}', 5, 3600):
                mail_code(user['email'], 'verify', user['full_name'])
            flash('Please verify your email first. We sent you a new code.', 'success')
            return redirect(url_for('verify_email'))
        elif status == 'suspended':
            flash('This business account is suspended. Please contact support.', 'error')
        elif status == 'disabled':
            flash('Your account is disabled. Please contact your administrator.', 'error')
        else:
            rate_clear(k_id)
            sid = start_session(user)
            weak = password_problem(pw, user['username'], user['email'] or '')
            session.clear()
            t = time.time()
            session.update({
                'user_id': user['id'], 'username': user['username'], 'full_name': user['full_name'],
                'role': user['role'], 'branch_id': user['branch_id'],
                'branch_name': user['branch_name'] or 'All Branches',
                'business_id': user['business_id'], 'home_business_id': user['business_id'],
                'business_name': user['business_name'] or 'My Business',
                'is_super': bool(user['is_super']), 'force_pw': bool(weak),
                'sid': sid, 'last_active': t, 'last_touch': t})
            log_action(user['id'], user['username'], 'login')
            return redirect(url_for('pos' if user['role'] == 'cashier' else 'dashboard'))
    return render_template('login.html')


@app.route('/logout')
def logout():
    if 'user_id' in session:
        idle = request.args.get('reason') == 'idle'
        end_session(session.get('sid'), 'timeout' if idle else 'logout')
        log_action(session['user_id'], session['username'], 'logout')
        session.clear()
        if idle:
            session['notice'] = 'You were signed out after 5 minutes of inactivity. Please sign in again.'
    return redirect(url_for('login'))


@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        f = request.form
        if not rate_hit(f'signup:{client_ip()}', 5, 3600):
            flash('Too many sign-up attempts. Please try again later.', 'error')
            return render_template('signup.html', f=f)
        biz, name = clean_text(f.get('business_name'), 80), clean_text(f.get('full_name'), 120)
        email = f.get('email', '').strip().lower()
        phone = normalize_phone(f.get('phone'))
        pw, pw2 = f.get('password', ''), f.get('confirm_password', '')
        errors = []
        if len(biz) < 2: errors.append('Enter your business name.')
        if len(name) < 2: errors.append('Enter your full name.')
        if not valid_email(email): errors.append('Enter a valid email address.')
        if not phone: errors.append('Enter a valid phone number, for example +255712345678.')
        if pw != pw2: errors.append('The two passwords do not match.')
        problem = password_problem(pw, email, name)
        if problem: errors.append(problem)
        c = db()
        if not errors:
            ex = c.execute('''SELECT u.id, u.email_verified, u.business_id,
                              (SELECT status FROM businesses WHERE id=u.business_id) AS bstatus
                              FROM users u WHERE LOWER(u.email)=? OR LOWER(u.username)=? LIMIT 1''',
                           (email, email)).fetchone()
            if ex and (ex['email_verified'] or ex['bstatus'] != 'pending'):
                errors.append('This email is already registered. Sign in or reset your password.')
            elif ex:        # an unfinished sign-up with this email: start over
                c.execute('DELETE FROM users WHERE id=?', (ex['id'],))
                c.execute('DELETE FROM branches WHERE business_id=?', (ex['business_id'],))
                c.execute("DELETE FROM businesses WHERE id=? AND status='pending'", (ex['business_id'],))
        if errors:
            for e in errors:
                flash(e, 'error')
            return render_template('signup.html', f=f)
        try:
            bid = c.execute('INSERT INTO businesses (name, phone, email, status) VALUES (?,?,?,?)',
                            (biz, phone, email, 'pending')).lastrowid
            br = c.execute('INSERT INTO branches (name, location, phone, business_id) VALUES (?,?,?,?)',
                           ('Main Branch', '', phone, bid)).lastrowid
            uid = c.execute('''INSERT INTO users (full_name, username, password, role, branch_id,
                               business_id, email, phone, email_verified, active)
                               VALUES (?,?,?,?,?,?,?,?,0,0)''',
                            (name, email, hash_password(pw), 'admin', br, bid, email, phone)).lastrowid
            c.execute('UPDATE businesses SET owner_id=? WHERE id=?', (uid, bid))
            c.commit()
        except Exception:
            c.rollback()
            flash('Could not create the account. This email may already be registered.', 'error')
            return render_template('signup.html', f=f)
        mail_code(email, 'verify', name)
        session['pending_email'] = email
        return redirect(url_for('verify_email'))
    return render_template('signup.html', f={})


@app.route('/verify-email', methods=['GET', 'POST'])
def verify_email():
    email = session.get('pending_email')
    if not email:
        return redirect(url_for('signup'))
    if request.method == 'POST':
        if not rate_hit(f'verify:{client_ip()}', 20, 900):
            flash('Too many attempts. Please wait a few minutes.', 'error')
        else:
            ok, msg = check_code(email, 'verify', request.form.get('code', '').strip()[:10])
            if ok:
                c = db()
                u = c.execute('SELECT id, business_id FROM users WHERE LOWER(email)=?', (email,)).fetchone()
                if u:
                    c.execute('UPDATE users SET email_verified=1, active=1 WHERE id=?', (u['id'],))
                    c.execute("UPDATE businesses SET status='active' WHERE id=? AND status='pending'",
                              (u['business_id'],))
                    c.commit()
                session.pop('pending_email', None)
                flash('Email verified! You can sign in now.', 'success')
                return redirect(url_for('login'))
            flash(msg, 'error')
    return render_template('verify_email.html', masked=mask(email))


@app.route('/verify-email/resend', methods=['POST'])
def verify_resend():
    email = session.get('pending_email')
    if not email:
        return redirect(url_for('signup'))
    u = db().execute('SELECT full_name FROM users WHERE LOWER(email)=? AND email_verified=0', (email,)).fetchone()
    last = db().execute("SELECT COUNT(*) FROM auth_codes WHERE email=? AND purpose='verify' "
                        "AND created_at > DATE_SUB(NOW(), INTERVAL 60 SECOND)", (email,)).fetchone()[0]
    if last:
        flash('Please wait a minute before asking for another code.', 'error')
    elif u and rate_hit(f'resend:{email}', 5, 3600):
        mail_code(email, 'verify', u['full_name'])
        flash('A new code was sent.', 'success')
    else:
        flash('Could not send a new code. Try again later.', 'error')
    return redirect(url_for('verify_email'))


@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()[:190]
        if valid_email(email) and rate_hit(f'forgot:ip:{client_ip()}', 10, 3600) \
                and rate_hit(f'forgot:{email}', 3, 3600):
            u = db().execute('SELECT full_name FROM users WHERE LOWER(email)=? AND email_verified=1 AND active=1',
                             (email,)).fetchone()
            if u:
                mail_code(email, 'reset', u['full_name'])
        session['reset_email'] = email          # same reply whether or not the account exists
        flash('If that email has an account, we sent a 6-digit code to it.', 'success')
        return redirect(url_for('reset_password'))
    return render_template('forgot_password.html')


@app.route('/reset-password', methods=['GET', 'POST'])
def reset_password():
    email = session.get('reset_email')
    if not email:
        return redirect(url_for('forgot_password'))
    if request.method == 'POST':
        pw, pw2 = request.form.get('password', ''), request.form.get('confirm_password', '')
        problem = password_problem(pw, email)
        if not rate_hit(f'reset:{client_ip()}', 20, 900):
            flash('Too many attempts. Please wait a few minutes.', 'error')
        elif pw != pw2:
            flash('The two passwords do not match.', 'error')
        elif problem:
            flash(problem, 'error')
        else:
            ok, msg = check_code(email, 'reset', request.form.get('code', '').strip()[:10])
            if not ok:
                flash(msg, 'error')
            else:
                c = db()
                u = c.execute('SELECT id, full_name FROM users WHERE LOWER(email)=?', (email,)).fetchone()
                if u:
                    c.execute('UPDATE users SET password=? WHERE id=?', (hash_password(pw), u['id']))
                    c.execute("UPDATE user_sessions SET logout_at=NOW(), end_reason='logout' "
                              "WHERE user_id=? AND logout_at IS NULL", (u['id'],))
                    c.commit()
                    send_email(email, 'Your password was changed - Noddy Store POS',
                               '<p>Your Noddy Store POS password was just changed. If this was not you, '
                               'contact support immediately.</p>', 'Your password was changed.')
                session.pop('reset_email', None)
                flash('Password changed. Please sign in with your new password.', 'success')
                return redirect(url_for('login'))
    return render_template('reset_password.html', masked=mask(email) if '@' in email else email)


@app.route('/account', methods=['GET', 'POST'])
def account():
    c, uid = db(), session['user_id']
    if request.method == 'POST':
        act = request.form.get('action')
        if act == 'password':
            u = c.execute('SELECT password, username, email, full_name FROM users WHERE id=?', (uid,)).fetchone()
            cur, new, conf = (request.form.get(k, '') for k in ('current_password', 'new_password', 'confirm_password'))
            problem = password_problem(new, u['username'], u['email'] or '', u['full_name'])
            if not rate_hit(f'pw:{uid}', 5, 900):
                flash('Too many attempts. Please wait a few minutes.', 'error')
            elif not check_password(u['password'], cur):
                flash('Your current password is not correct.', 'error')
            elif new != conf:
                flash('The two new passwords do not match.', 'error')
            elif problem:
                flash(problem, 'error')
            else:
                c.execute('UPDATE users SET password=? WHERE id=?', (hash_password(new), uid))
                c.execute("UPDATE user_sessions SET logout_at=NOW(), end_reason='logout' "
                          "WHERE user_id=? AND id<>? AND logout_at IS NULL", (uid, session.get('sid') or 0))
                c.commit()
                session['force_pw'] = False
                audit('password_change')
                flash('Password changed. Other devices were signed out.', 'success')
                return redirect(url_for('pos' if session['role'] == 'cashier' else 'dashboard'))
        elif act == 'business' and session.get('role') == 'admin':
            name = clean_text(request.form.get('business_name'), 80)
            phone = normalize_phone(request.form.get('phone'))
            if len(name) < 2 or not phone:
                flash('Enter a business name and a valid phone number.', 'error')
            else:
                c.execute('UPDATE businesses SET name=?, phone=? WHERE id=?', (name, phone, _i('business_id')))
                c.commit()
                session['business_name'] = name
                flash('Business profile saved.', 'success')
        return redirect(url_for('account'))
    biz = c.execute('SELECT * FROM businesses WHERE id=?', (_i('business_id'),)).fetchone()
    return render_template('account.html', biz=biz, forced=session.get('force_pw'))


@app.route('/profile/change_password', methods=['POST'])
def change_own_password():
    return redirect(url_for('account'))


# ═══════════════════ platform (super admin) ═══════════════════
@app.route('/platform')
def platform():
    c = db()
    biz = c.execute('''SELECT COUNT(*) AS total,
        COALESCE(SUM(status='active'),0) AS active, COALESCE(SUM(status='pending'),0) AS pending,
        COALESCE(SUM(status='suspended'),0) AS suspended,
        COALESCE(SUM(created_at >= DATE_SUB(NOW(), INTERVAL 7 DAY)),0) AS new7 FROM businesses''').fetchone()
    usr = c.execute('SELECT COUNT(*) AS total, COALESCE(SUM(email_verified=1 AND active=1),0) AS live FROM users').fetchone()
    online = c.execute(f'''SELECT COUNT(DISTINCT s.user_id) FROM user_sessions s
                           WHERE s.logout_at IS NULL AND s.last_seen >= DATE_SUB(NOW(), INTERVAL {IDLE_SECONDS} SECOND)''').fetchone()[0]
    rows = c.execute(f'''
        SELECT b.id, b.name, b.phone, b.email, b.status, b.created_at, o.full_name AS owner_name,
          (SELECT COUNT(*) FROM users u WHERE u.business_id=b.id) AS users_count,
          (SELECT COUNT(*) FROM branches br WHERE br.business_id=b.id) AS branches_count,
          (SELECT MAX(s.last_seen) FROM user_sessions s JOIN users u2 ON s.user_id=u2.id
           WHERE u2.business_id=b.id) AS last_active,
          (SELECT COUNT(DISTINCT s.user_id) FROM user_sessions s JOIN users u3 ON s.user_id=u3.id
           WHERE u3.business_id=b.id AND s.logout_at IS NULL
             AND s.last_seen >= DATE_SUB(NOW(), INTERVAL {IDLE_SECONDS} SECOND)) AS online_now
        FROM businesses b LEFT JOIN users o ON b.owner_id=o.id ORDER BY b.created_at DESC''').fetchall()
    return render_template('platform.html', biz=biz, usr=usr, online=online, rows=rows)


@app.route('/platform/status/<int:bid>', methods=['POST'])
def platform_status(bid):
    act = request.form.get('action')
    if bid == _i('home_business_id') or act not in ('suspend', 'activate'):
        return deny('You cannot change your own business.', 400)
    db().execute('UPDATE businesses SET status=? WHERE id=? AND status<>?',
                 ('suspended' if act == 'suspend' else 'active', bid, 'pending'))
    db().commit()
    audit(f'business_{act}', f'business {bid}')
    flash('Account updated.', 'success')
    return redirect(url_for('platform'))


@app.route('/platform/switch/<int:bid>', methods=['POST'])
def platform_switch(bid):
    b = db().execute('SELECT id, name FROM businesses WHERE id=?', (bid,)).fetchone()
    if not b:
        return deny('Business not found.', 404)
    session['business_id'], session['business_name'] = b['id'], b['name']
    audit('business_open', f'business {bid}')
    return redirect(url_for('dashboard'))


@app.route('/platform/exit', methods=['POST'])
def platform_exit():
    b = db().execute('SELECT id, name FROM businesses WHERE id=?', (_i('home_business_id'),)).fetchone()
    if b:
        session['business_id'], session['business_name'] = b['id'], b['name']
    return redirect(url_for('platform'))


@app.route('/api/heartbeat', methods=['POST'])
def api_heartbeat():
    return jsonify({'ok': True})


@app.route('/api/online')
def api_online():
    rows = online_users()
    return jsonify({'count': len(rows), 'users': [
        {'id': r['id'], 'full_name': r['full_name'], 'role': r['role'],
         'branch_name': r['branch_name'] or '—',
         'since': clock(r['since']), 'last_seen': clock(r['last_seen'])} for r in rows]})


@app.route('/api/leave', methods=['POST'])
def api_leave():
    sid = session.get('sid')
    if sid:
        db().execute('UPDATE user_sessions SET last_seen=NOW() WHERE id=? AND logout_at IS NULL', (sid,))
        db().commit()
    return ('', 204)


# ═══════════════════ dashboard ═══════════════════
@app.route('/')
def dashboard():
    c = db()
    today = datetime.now().strftime('%Y-%m-%d')
    yday = (datetime.now() - dt.timedelta(days=1)).strftime('%Y-%m-%d')
    bs, be, bp = bf('s.branch_id'), bf('branch_id'), bf('p.branch_id')
    pl, prev = pnl(today, today), pnl(yday, yday)
    rev_change = ((pl['revenue'] - prev['revenue']) / prev['revenue'] * 100) if prev['revenue'] > 0 else None
    one = lambda sql, *a: c.execute(sql, a).fetchone()[0]
    low_items = c.execute(f'''
        SELECT p.name, p.stock_qty, p.min_stock, p.unit, cat.name AS cat_name, b.name AS branch_name
        FROM products p LEFT JOIN categories cat ON p.category_id=cat.id
        LEFT JOIN branches b ON p.branch_id=b.id
        WHERE p.active=1 AND p.stock_qty<=p.min_stock {bp} ORDER BY p.stock_qty ASC LIMIT 12''').fetchall()
    recent = c.execute(f'''
        SELECT s.*, u.full_name AS cashier, b.name AS branch_name FROM sales s
        LEFT JOIN users u ON s.user_id=u.id LEFT JOIN branches b ON s.branch_id=b.id
        WHERE 1=1 {bs} ORDER BY s.created_at DESC LIMIT 8''').fetchall()
    mm = c.execute(f'''SELECT COALESCE(SUM(amount),0) AS total, COUNT(*) AS `count`
                       FROM mobile_money_transactions
                       WHERE {dr('created_at')} AND `type`='credit' {be}''', (today, today)).fetchone()
    return render_template('dashboard.html',
        revenue_today=pl['revenue'], cost_today=pl['cost'], gross_today=pl['gross_profit'],
        net_today=pl['net_profit'], expenses_today=pl['expenses'], txns_today=pl['transactions'],
        rev_change=rev_change,
        total_products=one(f"SELECT COUNT(*) FROM products p WHERE p.active=1 {bp}"),
        total_customers=one(f"SELECT COUNT(*) FROM customers WHERE 1=1 {be}"),
        total_staff=one(f"SELECT COUNT(*) FROM users u WHERE u.active=1 AND u.role<>'admin' {ubf('u')}"),
        debit_customers=one(f"SELECT COUNT(*) FROM customers WHERE debit_balance>0 {be}"),
        low_stock_items=low_items,
        low_stock_count=one(f"SELECT COUNT(*) FROM products p WHERE p.active=1 AND p.stock_qty<=p.min_stock {bp}"),
        branches=branch_list(), recent_sales=recent, mm_today=mm, today=today)


# ═══════════════════ branches ═══════════════════
@app.route('/branches')
def branches():
    return render_template('branches.html', branches=branch_list())


@app.route('/branches/add', methods=['POST'])
def add_branch():
    name = clean_text(request.form.get('name'), 120)
    if not name:
        return deny('Enter a branch name.')
    db().execute('INSERT INTO branches (name, location, phone, business_id) VALUES (?,?,?,?)',
                 (name, clean_text(request.form.get('location'), 200),
                  clean_text(request.form.get('phone'), 40), _i('business_id')))
    db().commit()
    audit('branch_add', name)
    flash('Branch added!', 'success')
    return redirect(url_for('branches'))


@app.route('/branches/delete/<int:bid>', methods=['POST'])
def delete_branch(bid):
    c = db()
    n = c.execute('''SELECT (SELECT COUNT(*) FROM products WHERE branch_id=?) +
                     (SELECT COUNT(*) FROM users WHERE branch_id=?) +
                     (SELECT COUNT(*) FROM sales WHERE branch_id=?) AS n''', (bid, bid, bid)).fetchone()['n']
    if n:
        return deny('This branch still has products, staff or sales. Move or remove them first.')
    if c.execute('SELECT COUNT(*) FROM branches WHERE business_id=?', (_i('business_id'),)).fetchone()[0] <= 1:
        return deny('Keep at least one branch. You cannot delete your only branch.')
    name = c.execute('SELECT name FROM branches WHERE id=?', (bid,)).fetchone()['name']
    c.execute('DELETE FROM branches WHERE id=?', (bid,))
    c.commit()
    audit('branch_delete', name)
    flash('Branch deleted!', 'success')
    return redirect(url_for('branches'))


# ═══════════════════ users / staff accounts ═══════════════════
def _target(uid):
    return db().execute('''SELECT u.*, (SELECT owner_id FROM businesses WHERE id=u.business_id) AS owner_id
                           FROM users u WHERE u.id=?''', (uid,)).fetchone()


def _protected(t):
    return t['is_super'] or t['id'] == t['owner_id'] or t['id'] == session['user_id']


@app.route('/users')
def users():
    rows = db().execute(f'''
        SELECT u.id, u.full_name, u.username, u.role, u.branch_id, u.active, u.created_at,
               b.name AS branch_name,
               EXISTS(SELECT 1 FROM user_sessions s WHERE s.user_id=u.id AND {ACTIVE_SQL}) AS is_online
        FROM users u LEFT JOIN branches b ON u.branch_id=b.id
        WHERE 1=1 {ubf('u')} ORDER BY u.full_name''').fetchall()
    return render_template('users.html', users=rows, branches=branch_list())


@app.route('/users/add', methods=['POST'])
def add_user():
    f = request.form
    name, uname, role, pw = clean_text(f.get('full_name'), 120), f.get('username', '').strip().lower(), f.get('role'), f.get('password', '')
    allowed = ('admin', 'manager', 'cashier') if session.get('is_super') else ('manager', 'cashier')
    problem = password_problem(pw, uname, name)
    if len(name) < 2 or not re.fullmatch(r'[a-z0-9._@\-]{3,60}', uname):
        return deny('Enter a full name and a username of 3-60 letters, numbers or . _ - @')
    if role not in allowed:
        return deny('That role is not allowed.', 403)
    if problem:
        return deny(problem)
    try:
        db().execute('''INSERT INTO users (full_name, username, password, role, branch_id, business_id,
                        email_verified, active) VALUES (?,?,?,?,?,?,1,1)''',
                     (name, uname, hash_password(pw), role, int(f.get('branch_id') or 0) or None, _i('business_id')))
        db().commit()
    except Exception:
        db().rollback()
        return deny('That username is already taken. Try another one.')
    audit('user_add', uname)
    flash(f'User "{uname}" added. They can sign in now.', 'success')
    return redirect(url_for('users'))


@app.route('/users/edit/<int:uid>', methods=['POST'])
def edit_user(uid):
    t, f = _target(uid), request.form
    allowed = ('admin', 'manager', 'cashier') if session.get('is_super') else ('manager', 'cashier')
    uname = f.get('username', '').strip().lower()
    if t['is_super'] and uid != session['user_id']:
        return deny('Not allowed.', 403)
    role = f.get('role') if uid != session['user_id'] and t['id'] != t['owner_id'] else t['role']
    if role not in allowed and role != t['role']:
        return deny('That role is not allowed.', 403)
    if not re.fullmatch(r'[a-z0-9._@\-]{3,60}', uname):
        return deny('Username must be 3-60 letters, numbers or . _ - @')
    try:
        db().execute('UPDATE users SET full_name=?, username=?, role=?, branch_id=? WHERE id=?',
                     (clean_text(f.get('full_name'), 120), uname, role, int(f.get('branch_id') or 0) or None, uid))
        db().commit()
    except Exception:
        db().rollback()
        return deny('That username is already taken.')
    flash('User updated!', 'success')
    return redirect(url_for('users'))


@app.route('/users/change_password/<int:uid>', methods=['POST'])
def change_password(uid):
    t, new = _target(uid), request.form.get('new_password', '')
    problem = password_problem(new, t['username'], t['full_name'])
    if t['is_super'] and uid != session['user_id']:
        return deny('Not allowed.', 403)
    if new != request.form.get('confirm_password', ''):
        return deny('The two passwords do not match.')
    if problem:
        return deny(problem)
    db().execute('UPDATE users SET password=? WHERE id=?', (hash_password(new), uid))
    db().execute("UPDATE user_sessions SET logout_at=NOW(), end_reason='logout' WHERE user_id=? AND logout_at IS NULL", (uid,))
    db().commit()
    audit('password_set_by_admin', t['username'])
    flash(f'Password changed for {t["username"]}. They were signed out.', 'success')
    return redirect(url_for('users'))


@app.route('/users/delete/<int:uid>', methods=['POST'])
def delete_user(uid):
    if _protected(_target(uid)):
        return deny('This account cannot be deleted.', 403)
    db().execute('DELETE FROM users WHERE id=?', (uid,))
    db().commit()
    audit('user_delete', f'user {uid}')
    flash('User deleted!', 'success')
    return redirect(url_for('users'))


@app.route('/users/toggle/<int:uid>', methods=['POST'])
def toggle_user(uid):
    if _protected(_target(uid)):
        return deny('This account cannot be disabled.', 403)
    db().execute('UPDATE users SET active=1-active WHERE id=?', (uid,))
    db().commit()
    flash('User status updated. A disabled user is signed out within 30 seconds.', 'success')
    return redirect(url_for('users'))


# ═══════════════════ departments / categories ═══════════════════
@app.route('/departments')
def departments():
    rows = db().execute(f'''
        SELECT d.*, b.name AS branch_name, COUNT(c.id) AS cat_count FROM departments d
        LEFT JOIN branches b ON d.branch_id=b.id LEFT JOIN categories c ON c.department_id=d.id
        WHERE 1=1 {bf('d.branch_id')} GROUP BY d.id, b.name ORDER BY d.name''').fetchall()
    return render_template('departments.html', depts=rows, branches=branch_list())


@app.route('/departments/add', methods=['POST'])
def add_department():
    name = clean_text(request.form.get('name'), 120)
    if not name:
        return deny('Enter a department name.')
    db().execute('INSERT INTO departments (name, description, branch_id) VALUES (?,?,?)',
                 (name, clean_text(request.form.get('description'), 255), request.form['branch_id']))
    db().commit()
    flash('Department added!', 'success')
    return redirect(url_for('departments'))


@app.route('/departments/delete/<int:did>', methods=['POST'])
def delete_department(did):
    db().execute('DELETE FROM departments WHERE id=?', (did,))
    db().commit()
    flash('Department deleted!', 'success')
    return redirect(url_for('departments'))


@app.route('/categories')
def categories():
    rows = db().execute(f'''
        SELECT c.*, d.name AS dept_name, COUNT(p.id) AS product_count FROM categories c
        JOIN departments d ON c.department_id=d.id
        LEFT JOIN products p ON p.category_id=c.id AND p.active=1
        WHERE 1=1 {bf('d.branch_id')} GROUP BY c.id, d.name ORDER BY c.name''').fetchall()
    return render_template('categories.html', cats=rows, depts=dept_list())


@app.route('/categories/add', methods=['POST'])
def add_category():
    name = clean_text(request.form.get('name'), 120)
    if not name:
        return deny('Enter a category name.')
    db().execute('INSERT INTO categories (name, department_id, description) VALUES (?,?,?)',
                 (name, request.form['department_id'], clean_text(request.form.get('description'), 255)))
    db().commit()
    flash('Category added!', 'success')
    return redirect(url_for('categories'))


@app.route('/categories/delete/<int:cid>', methods=['POST'])
def delete_category(cid):
    db().execute('DELETE FROM categories WHERE id=?', (cid,))
    db().commit()
    flash('Category deleted!', 'success')
    return redirect(url_for('categories'))


# ═══════════════════ products ═══════════════════
@app.route('/products')
def products():
    q, cat, dept = request.args.get('q', '')[:80], request.args.get('cat', ''), request.args.get('dept', '')
    sql = f'''SELECT p.*, c.name AS cat_name, d.name AS dept_name, b.name AS branch_name
              FROM products p LEFT JOIN categories c ON p.category_id=c.id
              LEFT JOIN departments d ON c.department_id=d.id LEFT JOIN branches b ON p.branch_id=b.id
              WHERE p.active=1 {bf('p.branch_id')}'''
    params = []
    if q:
        sql += ' AND (p.name LIKE ? OR p.barcode LIKE ?)'
        params += [f'%{q}%', f'%{q}%']
    if cat.isdigit():
        sql += ' AND p.category_id=?'
        params.append(cat)
    if dept.isdigit():
        sql += ' AND d.id=?'
        params.append(dept)
    prods = db().execute(sql + ' ORDER BY p.name', params).fetchall()
    return render_template('products.html', prods=prods, cats=cat_list(), depts=dept_list(),
                           branches=branch_list(), search=q, cat_id=cat, dept_id=dept)


def _product_values():
    f = request.form
    return (clean_text(f.get('name'), 200), clean_text(f.get('barcode'), 80) or None,
            f.get('category_id') or None, f.get('branch_id'),
            fnum('buying_price'), fnum('selling_price'), inum('stock_qty'), inum('min_stock', 5),
            clean_text(f.get('unit'), 20) or 'pcs', clean_text(f.get('description'), 500))


@app.route('/products/add', methods=['POST'])
def add_product():
    v = _product_values()
    if not v[0]:
        return deny('Enter a product name.')
    try:
        cur = db().execute('''INSERT INTO products (name, barcode, category_id, branch_id, buying_price,
                              selling_price, stock_qty, min_stock, unit, description)
                              VALUES (?,?,?,?,?,?,?,?,?,?)''', v)
        if v[6] > 0:
            log_move(cur.lastrowid, v[3], 'opening', v[6], v[6], 'Opening stock', 'Added with the product')
        db().commit()
        flash('Product added!', 'success')
    except Exception:
        db().rollback()
        return deny('Could not save. That barcode may already exist.')
    return redirect(url_for('products'))


@app.route('/products/edit/<int:pid>', methods=['GET', 'POST'])
def edit_product(pid):
    if request.method == 'POST':
        try:
            v = _product_values()
            old = db().execute('SELECT stock_qty FROM products WHERE id=?', (pid,)).fetchone()['stock_qty']
            db().execute('''UPDATE products SET name=?, barcode=?, category_id=?, branch_id=?,
                            buying_price=?, selling_price=?, stock_qty=?, min_stock=?, unit=?,
                            description=? WHERE id=?''', v + (pid,))
            if v[6] != old:
                log_move(pid, v[3], 'correction', v[6] - old, v[6], 'Product edited', 'Quantity changed in the product form')
            db().commit()
            flash('Product updated!', 'success')
        except Exception:
            db().rollback()
            return deny('Could not save. That barcode may already exist.')
        return redirect(url_for('products'))
    prod = db().execute('SELECT * FROM products WHERE id=?', (pid,)).fetchone()
    return render_template('edit_product.html', prod=prod, cats=cat_list(),
                           depts=dept_list(), branches=branch_list())


@app.route('/products/delete/<int:pid>', methods=['POST'])
def delete_product(pid):
    db().execute('UPDATE products SET active=0 WHERE id=?', (pid,))
    db().commit()
    flash('Product removed!', 'success')
    return redirect(url_for('products'))


# ═══════════════════ stock ═══════════════════
@app.route('/stock')
def stock():
    bp, bs = bf('p.branch_id'), bf('s.branch_id')
    base = f'''SELECT p.*, c.name AS cat_name, d.name AS dept_name, b.name AS branch_name
               FROM products p LEFT JOIN categories c ON p.category_id=c.id
               LEFT JOIN departments d ON c.department_id=d.id LEFT JOIN branches b ON p.branch_id=b.id
               WHERE p.active=1 {bp}'''
    c = db()
    top = c.execute(f'''SELECT p.name, c.name AS cat_name, SUM(si.quantity) AS total_sold,
                        SUM(si.total_price) AS total_revenue FROM sale_items si
                        JOIN products p ON si.product_id=p.id JOIN sales s ON si.sale_id=s.id
                        LEFT JOIN categories c ON p.category_id=c.id WHERE 1=1 {bs}
                        GROUP BY p.id, p.name, c.name ORDER BY total_sold DESC LIMIT 10''').fetchall()
    return render_template('stock.html',
        low_stock=c.execute(f'{base} AND p.stock_qty<=p.min_stock ORDER BY p.stock_qty ASC').fetchall(),
        all_stock=c.execute(f'{base} ORDER BY p.name').fetchall(),
        top_selling=top, branches=branch_list(),
        add_reasons=list(ADD_REASONS), remove_reasons=list(REMOVE_REASONS))


@app.route('/stock/adjust/<int:pid>', methods=['POST'])
def adjust_stock(pid):
    mode, reason = request.form.get('mode', ''), request.form.get('reason', '')
    qty = inum('qty', 0, 0, 10**7)
    if mode not in ('add', 'remove'):
        return deny('Choose whether to add or remove stock.')
    if qty < 1:
        return deny('Enter a quantity of 1 or more.')
    if reason not in (ADD_REASONS if mode == 'add' else REMOVE_REASONS):
        return deny('Choose a reason for this change.')
    c = db()
    p = c.execute('SELECT name, branch_id, stock_qty FROM products WHERE id=?', (pid,)).fetchone()
    if mode == 'add':
        c.execute('UPDATE products SET stock_qty=stock_qty+? WHERE id=?', (qty, pid))
        change = qty
    else:
        r = c.execute('UPDATE products SET stock_qty=stock_qty-? WHERE id=? AND stock_qty>=?', (qty, pid, qty))
        if r.rowcount != 1:
            c.rollback()
            return deny(f'Cannot remove {qty}: only {p["stock_qty"]} of "{p["name"]}" is in stock.')
        change = -qty
    after = c.execute('SELECT stock_qty FROM products WHERE id=?', (pid,)).fetchone()[0]
    log_move(pid, p['branch_id'], mode, change, after, reason, request.form.get('note', ''))
    c.commit()
    flash(f'Stock updated: {p["name"]} now has {after}.', 'success')
    return redirect(url_for('stock'))


@app.route('/stock/transfer', methods=['POST'])
def transfer_stock():
    c = db()
    pid, frm, to = inum('product_id'), inum('from_branch'), inum('to_branch')
    qty = inum('quantity', 0, 0, 10**7)
    if qty < 1:
        return deny('Enter a quantity of 1 or more.')
    if frm == to:
        return deny('Choose two different branches: "From" and "To" are the same.')
    src = c.execute('SELECT * FROM products WHERE id=? AND active=1', (pid,)).fetchone()
    if not src:
        return deny('That product was not found.')
    if src['branch_id'] != frm:
        return deny(f'"{src["name"]}" is not stocked at the "From" branch you chose.')
    if src['stock_qty'] < qty:
        return deny(f'Only {src["stock_qty"]} of "{src["name"]}" is in stock at the "From" branch, '
                    f'so {qty} cannot be moved.')
    r = c.execute('UPDATE products SET stock_qty=stock_qty-? WHERE id=? AND stock_qty>=?', (qty, pid, qty))
    if r.rowcount != 1:
        c.rollback()
        return deny('The stock changed while you were transferring. Please try again.')
    names = {b['id']: b['name'] for b in c.execute('SELECT id, name FROM branches WHERE id IN (?,?)', (frm, to)).fetchall()}
    dest = c.execute('SELECT id FROM products WHERE name=? AND branch_id=? AND active=1', (src['name'], to)).fetchone()
    if dest:
        dest_id = dest['id']
        c.execute('UPDATE products SET stock_qty=stock_qty+? WHERE id=?', (qty, dest_id))
    else:
        dest_id = c.execute('''INSERT INTO products (name, category_id, branch_id, buying_price, selling_price,
                               stock_qty, min_stock, unit, description) VALUES (?,?,?,?,?,?,?,?,?)''',
                            (src['name'], src['category_id'], to, src['buying_price'], src['selling_price'],
                             qty, src['min_stock'], src['unit'], src['description'])).lastrowid
    in_after = c.execute('SELECT stock_qty FROM products WHERE id=?', (dest_id,)).fetchone()[0]
    log_move(pid, frm, 'transfer_out', -qty, src['stock_qty'] - qty, 'Transfer', 'To ' + names.get(to, ''))
    log_move(dest_id, to, 'transfer_in', qty, in_after, 'Transfer', 'From ' + names.get(frm, ''))
    c.execute('INSERT INTO stock_transfers (product_id, from_branch, to_branch, quantity, transferred_by) '
              'VALUES (?,?,?,?,?)', (pid, frm, to, qty, session['user_id']))
    c.commit()
    flash(f'Transferred {qty} of "{src["name"]}" from {names.get(frm, "")} to {names.get(to, "")}.', 'success')
    return redirect(url_for('stock'))


@app.route('/stock/history')
def stock_history():
    pid = request.args.get('product', '')
    sql = f'''SELECT m.*, p.name AS product_name, b.name AS branch_name, u.full_name AS user_name
              FROM stock_movements m JOIN products p ON m.product_id=p.id
              LEFT JOIN branches b ON m.branch_id=b.id LEFT JOIN users u ON m.user_id=u.id
              WHERE 1=1 {bf('p.branch_id')}'''
    params = []
    if pid.isdigit():
        sql += ' AND m.product_id=?'
        params.append(pid)
    c = db()
    rows = c.execute(sql + ' ORDER BY m.id DESC LIMIT 300', params).fetchall()
    prods = c.execute(f"SELECT p.id, p.name FROM products p WHERE p.active=1 {bf('p.branch_id')} ORDER BY p.name").fetchall()
    return render_template('stock_history.html', rows=rows, prods=prods, selected=pid, labels=MOVE_LABELS)


# ═══════════════════ customers / POS / sales ═══════════════════
@app.route('/customers')
def customers():
    rows = db().execute(f'''SELECT c.*, b.name AS branch_name FROM customers c
                            LEFT JOIN branches b ON c.branch_id=b.id
                            WHERE 1=1 {bf('c.branch_id')} ORDER BY c.full_name''').fetchall()
    return render_template('customers.html', custs=rows, branches=branch_list())


@app.route('/customers/add', methods=['POST'])
def add_customer():
    f = request.form
    name = clean_text(f.get('full_name'), 120)
    if not name:
        return deny('Enter the customer name.')
    db().execute('''INSERT INTO customers (full_name, phone, email, address, debit_limit, branch_id)
                    VALUES (?,?,?,?,?,?)''',
                 (name, clean_text(f.get('phone'), 40), clean_text(f.get('email'), 120),
                  clean_text(f.get('address'), 255), fnum('debit_limit'), f['branch_id']))
    db().commit()
    flash('Customer added!', 'success')
    return redirect(url_for('customers'))


@app.route('/customers/pay/<int:cid>', methods=['POST'])
def customer_pay(cid):
    amount = fnum('amount', lo=0.01)
    db().execute('UPDATE customers SET debit_balance=GREATEST(0, debit_balance-?) WHERE id=?', (amount, cid))
    db().commit()
    flash(f'Payment of TZS {amount:,.0f} recorded!', 'success')
    return redirect(url_for('customers'))


@app.route('/pos')
def pos():
    c = db()
    prods = c.execute(f'''SELECT p.*, c.name AS cat_name, d.name AS dept_name FROM products p
                          LEFT JOIN categories c ON p.category_id=c.id
                          LEFT JOIN departments d ON c.department_id=d.id
                          WHERE p.active=1 AND p.stock_qty>0 {bf('p.branch_id')} ORDER BY p.name''').fetchall()
    custs = c.execute(f"SELECT * FROM customers c WHERE 1=1 {bf('c.branch_id')} ORDER BY c.full_name").fetchall()
    return render_template('pos.html', products=prods, customers=custs, categories=cat_list())


@app.route('/pos/checkout', methods=['POST'])
def checkout():
    d = request.get_json(silent=True) or {}
    fail = lambda m: (jsonify({'success': False, 'message': m}), 200)
    payment = d.get('payment_type', 'cash')
    cart = d.get('cart') or []
    if payment not in ('cash', 'card', 'credit') or not cart or len(cart) > 200:
        return fail('Invalid sale.')
    try:
        paid = float(d.get('paid_amount') or 0)
        merged = {}
        for it in cart:                                  # quantities are the only thing we trust from the browser
            q = int(it['qty'])
            if not 1 <= q <= 100000:
                raise ValueError
            merged[int(it['id'])] = merged.get(int(it['id']), 0) + q
        if paid < 0:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return fail('Invalid sale.')
    c, lines, total, branches_used = db(), [], 0.0, set()
    for pid, qty in merged.items():
        p = c.execute(f'''SELECT p.id, p.name, p.selling_price, p.stock_qty, p.branch_id FROM products p
                          WHERE p.id=? AND p.active=1 {bf('p.branch_id')}''', (pid,)).fetchone()
        if not p:
            return fail('A product in the cart is not available.')
        if p['stock_qty'] < qty:
            return fail(f'Insufficient stock for {p["name"]}.')
        lines.append((p, qty))
        total += float(p['selling_price']) * qty
        branches_used.add(p['branch_id'])
    if len(branches_used) != 1:
        return fail('A sale can only contain products from one branch.')
    branch_id = branches_used.pop()
    cust_id = d.get('customer_id') or None
    if cust_id or payment == 'credit':
        cust = c.execute(f"SELECT * FROM customers c WHERE c.id=? {bf('c.branch_id')}", (cust_id or 0,)).fetchone()
        if not cust:
            return fail('Select a customer for a credit sale.' if payment == 'credit' else 'Customer not found.')
        if payment == 'credit' and cust['debit_limit'] > 0 and cust['debit_balance'] + total > cust['debit_limit']:
            return fail(f'Debit limit exceeded! Limit: TZS {cust["debit_limit"]:,.0f}')
    if payment == 'cash' and paid < total:
        return fail('The amount paid is less than the total.')
    paid = 0 if payment == 'credit' else paid
    rno = receipt_no()
    sale_id = c.execute('''INSERT INTO sales (receipt_no, branch_id, user_id, customer_id, total_amount,
                           paid_amount, change_amount, payment_type, notes) VALUES (?,?,?,?,?,?,?,?,?)''',
                        (rno, branch_id, session['user_id'], cust_id, total, paid,
                         max(0, paid - total) if payment == 'cash' else 0, payment,
                         clean_text(d.get('notes'), 255))).lastrowid
    out = []
    for p, qty in lines:
        ok = c.execute('UPDATE products SET stock_qty=stock_qty-? WHERE id=? AND stock_qty>=?', (qty, p['id'], qty))
        if ok.rowcount != 1:                              # someone else sold the last items first
            c.rollback()
            return fail(f'Insufficient stock for {p["name"]}.')
        price = float(p['selling_price'])
        c.execute('INSERT INTO sale_items (sale_id, product_id, quantity, unit_price, total_price) VALUES (?,?,?,?,?)',
                  (sale_id, p['id'], qty, price, price * qty))
        after = c.execute('SELECT stock_qty FROM products WHERE id=?', (p['id'],)).fetchone()[0]
        log_move(p['id'], branch_id, 'sale', -qty, after, 'Sale', rno)
        out.append({'name': p['name'], 'qty': qty, 'price': price, 'total': price * qty})
    if payment == 'credit':
        c.execute('UPDATE customers SET debit_balance=debit_balance+? WHERE id=?', (total, cust_id))
    c.commit()
    br = c.execute('SELECT name FROM branches WHERE id=?', (branch_id,)).fetchone()
    return jsonify({'success': True, 'receipt_no': rno, 'total': total, 'paid': paid,
                    'change': max(0, paid - total) if payment == 'cash' else 0, 'payment': payment,
                    'items': out, 'cashier': session['full_name'], 'business': session['business_name'],
                    'branch': br['name'] if br else '',
                    'datetime': datetime.now().strftime('%Y-%m-%d %H:%M:%S')})


@app.route('/sales')
def sales():
    today = datetime.now().strftime('%Y-%m-%d')
    d1, d2 = request.args.get('from', today), request.args.get('to', today)
    scope = bf('s.branch_id') + (f" AND s.user_id={_i('user_id')}" if session['role'] == 'cashier' else '')
    c = db()
    rows = c.execute(f'''SELECT s.*, u.full_name AS cashier, b.name AS branch_name, cu.full_name AS customer_name
                         FROM sales s LEFT JOIN users u ON s.user_id=u.id LEFT JOIN branches b ON s.branch_id=b.id
                         LEFT JOIN customers cu ON s.customer_id=cu.id
                         WHERE {dr('s.created_at')} {scope} ORDER BY s.created_at DESC''', (d1, d2)).fetchall()
    totals = c.execute(f'''SELECT COALESCE(SUM(total_amount),0) AS total, COUNT(*) AS `count`
                           FROM sales s WHERE {dr('s.created_at')} {scope}''', (d1, d2)).fetchone()
    return render_template('sales.html', sale_list=rows, totals=totals, date_from=d1, date_to=d2)


@app.route('/sales/<int:sid>')
def sale_detail(sid):
    c = db()
    sale = c.execute('''SELECT s.*, u.full_name AS cashier, b.name AS branch_name, cu.full_name AS customer_name
                        FROM sales s LEFT JOIN users u ON s.user_id=u.id LEFT JOIN branches b ON s.branch_id=b.id
                        LEFT JOIN customers cu ON s.customer_id=cu.id WHERE s.id=?''', (sid,)).fetchone()
    items = c.execute('''SELECT si.*, p.name AS product_name, p.unit FROM sale_items si
                         JOIN products p ON si.product_id=p.id WHERE si.sale_id=?''', (sid,)).fetchall()
    return render_template('sale_detail.html', sale=sale, items=items)


# ═══════════════════ expenses / reports ═══════════════════
@app.route('/expenses')
def expenses():
    month = request.args.get('from', datetime.now().strftime('%Y-%m'))[:7]
    first, c = month + '-01', db()
    exps = c.execute(f'''SELECT e.*, b.name AS branch_name, u.full_name AS recorded_by_name FROM expenses e
                         LEFT JOIN branches b ON e.branch_id=b.id LEFT JOIN users u ON e.recorded_by=u.id
                         WHERE {mr('e.created_at')} {bf('e.branch_id')} ORDER BY e.created_at DESC''',
                      (first, first)).fetchall()
    total = c.execute(f"SELECT COALESCE(SUM(amount),0) FROM expenses WHERE {mr('created_at')} {bf('branch_id')}",
                      (first, first)).fetchone()[0]
    by_cat = c.execute(f'''SELECT category, COALESCE(SUM(amount),0) AS total FROM expenses
                           WHERE {mr('created_at')} {bf('branch_id')} GROUP BY category ORDER BY total DESC''',
                       (first, first)).fetchall()
    return render_template('expenses.html', exps=exps, total_exp=total, by_cat=by_cat,
                           month=month, branches=branch_list())


@app.route('/expenses/add', methods=['POST'])
def add_expense():
    f = request.form
    branch = f.get('branch_id') or session.get('branch_id')
    desc = clean_text(f.get('description'), 255)
    if not desc or not branch:
        return deny('Enter a description and choose a branch.')
    db().execute('INSERT INTO expenses (branch_id, category, description, amount, recorded_by) VALUES (?,?,?,?,?)',
                 (branch, clean_text(f.get('category'), 60), desc, fnum('amount', lo=0.01), session['user_id']))
    db().commit()
    flash('Expense recorded!', 'success')
    return redirect(url_for('expenses'))


@app.route('/expenses/delete/<int:eid>', methods=['POST'])
def delete_expense(eid):
    db().execute('DELETE FROM expenses WHERE id=?', (eid,))
    db().commit()
    flash('Expense deleted!', 'success')
    return redirect(url_for('expenses'))


def generate_expense_advice(revenue, gross, net, exp, margin, by_cat):
    if revenue == 0:
        return [{'type': 'info', 'title': 'No sales data yet', 'message': 'Record some sales to get financial advice.'}]
    out, ratio = [], exp / revenue * 100
    if net < 0:
        out.append({'type': 'danger', 'title': 'Business is running at a loss!',
                    'message': f'Losing TZS {abs(net):,.0f}. Reduce expenses or raise prices now.'})
    elif net < gross * 0.1:
        out.append({'type': 'warning', 'title': 'Net profit is very low',
                    'message': f'Net margin is only {net / revenue * 100:.1f}%. Reduce operating costs.'})
    else:
        out.append({'type': 'success', 'title': 'Business is profitable!',
                    'message': f'Net profit TZS {net:,.0f} ({net / revenue * 100:.1f}% margin).'})
    if ratio > 40:
        out.append({'type': 'danger', 'title': 'Expenses are too high',
                    'message': f'Expenses are {ratio:.1f}% of revenue. Target below 30%. Minimize them.'})
    elif ratio > 25:
        out.append({'type': 'warning', 'title': 'Expenses are moderate',
                    'message': f'Expenses are {ratio:.1f}% of revenue. Look for areas to cut.'})
    else:
        out.append({'type': 'success', 'title': 'Expenses well controlled',
                    'message': f'Expenses are only {ratio:.1f}% of revenue. Keep it the same.'})
    if margin < 10:
        out.append({'type': 'danger', 'title': 'Gross margin critically low',
                    'message': f'Only {margin:.1f}% gross margin. Review buying or selling prices.'})
    elif margin < 20:
        out.append({'type': 'warning', 'title': 'Gross margin needs improvement',
                    'message': f'{margin:.1f}% margin. Negotiate better supplier prices.'})
    else:
        out.append({'type': 'success', 'title': 'Good gross margin', 'message': f'{margin:.1f}% gross margin is healthy.'})
    if by_cat and by_cat[0]['total'] > revenue * 0.15:
        out.append({'type': 'warning', 'title': f'High spending on {by_cat[0]["category"]}',
                    'message': f'TZS {by_cat[0]["total"]:,.0f} ({by_cat[0]["total"] / revenue * 100:.1f}% of revenue). Consider reducing.'})
    return out


def _period():
    now, today = datetime.now(), datetime.now().strftime('%Y-%m-%d')
    p = request.args.get('period', 'daily')
    if p == 'weekly':
        return p, (now - dt.timedelta(days=7)).strftime('%Y-%m-%d'), today
    if p == 'monthly':
        return p, now.strftime('%Y-%m-01'), today
    if p == 'yearly':
        return p, now.strftime('%Y-01-01'), today
    return p, request.args.get('from', today), request.args.get('to', today)


@app.route('/reports')
def reports():
    period, d1, d2 = _period()
    bs, be, c = bf('s.branch_id'), bf('branch_id'), db()
    pl = pnl(d1, d2)
    daily = c.execute(f'''SELECT DATE(s.created_at) AS `day`, COALESCE(SUM(s.total_amount),0) AS total, COUNT(*) AS txns
                          FROM sales s WHERE {dr('s.created_at')} {bs} GROUP BY DATE(s.created_at) ORDER BY `day`''', (d1, d2)).fetchall()
    top_p = c.execute(f'''SELECT p.name, c.name AS cat_name, SUM(si.quantity) AS qty_sold, SUM(si.total_price) AS revenue,
                          SUM(si.quantity*p.buying_price) AS cost,
                          SUM(si.total_price)-SUM(si.quantity*p.buying_price) AS profit
                          FROM sale_items si JOIN sales s ON si.sale_id=s.id JOIN products p ON si.product_id=p.id
                          LEFT JOIN categories c ON p.category_id=c.id WHERE {dr('s.created_at')} {bs}
                          GROUP BY p.id, p.name, c.name ORDER BY qty_sold DESC LIMIT 10''', (d1, d2)).fetchall()
    top_c = c.execute(f'''SELECT c.name AS cat_name, d.name AS dept_name, SUM(si.quantity) AS qty_sold, SUM(si.total_price) AS revenue
                          FROM sale_items si JOIN sales s ON si.sale_id=s.id JOIN products p ON si.product_id=p.id
                          LEFT JOIN categories c ON p.category_id=c.id LEFT JOIN departments d ON c.department_id=d.id
                          WHERE {dr('s.created_at')} {bs} GROUP BY c.id, c.name, d.name ORDER BY revenue DESC LIMIT 8''', (d1, d2)).fetchall()
    exp_c = c.execute(f'''SELECT category, COALESCE(SUM(amount),0) AS total FROM expenses
                          WHERE {dr('created_at')} {be} GROUP BY category ORDER BY total DESC''', (d1, d2)).fetchall()
    return render_template('reports.html', period=period, date_from=d1, date_to=d2,
        revenue=pl['revenue'], cost=pl['cost'], gross_profit=pl['gross_profit'], net_profit=pl['net_profit'],
        total_expenses=pl['expenses'], margin=pl['margin'], daily_sales=daily, top_products=top_p,
        top_categories=top_c, exp_by_cat=exp_c, transactions=pl['transactions'],
        advice=generate_expense_advice(pl['revenue'], pl['gross_profit'], pl['net_profit'],
                                       pl['expenses'], pl['margin'], exp_c))


@app.route('/reports/pdf')
def report_pdf():
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet
        _, d1, d2 = _period()
        pl, c, bs = pnl(d1, d2), db(), bf('s.branch_id')
        tp = c.execute(f'''SELECT p.name, SUM(si.quantity) AS qty, SUM(si.total_price) AS rev,
                           SUM(si.total_price)-SUM(si.quantity*p.buying_price) AS profit
                           FROM sale_items si JOIN sales s ON si.sale_id=s.id JOIN products p ON si.product_id=p.id
                           WHERE {dr('s.created_at')} {bs} GROUP BY p.id, p.name ORDER BY qty DESC LIMIT 15''', (d1, d2)).fetchall()
        rev, net = pl['revenue'], pl['net_profit']
        pct = lambda v: f'{(v / rev * 100) if rev else 0:.1f}%'
        buf, styl = io.BytesIO(), getSampleStyleSheet()
        els = [Paragraph(f'{session["business_name"]} - FINANCIAL REPORT', styl['Title']),
               Paragraph(f'Period: {d1} to {d2} | Generated by: {session["full_name"]} | '
                         f'{datetime.now().strftime("%Y-%m-%d %H:%M")}', styl['Normal']), Spacer(1, 16),
               Paragraph('Profit & Loss', styl['Heading2'])]
        rows = [['Item', 'Amount (TZS)', 'Notes'],
                ['Total Revenue', f'{rev:,.0f}', f'{pl["transactions"]} transactions'],
                ['Cost of Goods Sold', f'{pl["cost"]:,.0f}', f'{pct(pl["cost"])} of revenue'],
                ['Gross Profit', f'{pl["gross_profit"]:,.0f}', f'{pl["margin"]:.1f}% margin'],
                ['Total Expenses', f'{pl["expenses"]:,.0f}', f'{pct(pl["expenses"])} of revenue'],
                ['NET PROFIT / LOSS', f'{net:,.0f}', 'PROFIT' if net >= 0 else 'LOSS']]
        t = Table(rows, colWidths=[200, 150, 130])
        t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1a1a2e')),
                               ('TEXTCOLOR', (0, 0), (-1, 0), colors.white), ('GRID', (0, 0), (-1, -1), .5, colors.grey),
                               ('FONTNAME', (0, 5), (-1, 5), 'Helvetica-Bold'), ('ALIGN', (1, 0), (1, -1), 'RIGHT')]))
        els += [t, Spacer(1, 20)]
        if tp:
            data = [['#', 'Product', 'Qty', 'Revenue', 'Profit']] + [
                [str(i), p['name'], str(p['qty']), f'{p["rev"]:,.0f}', f'{p["profit"]:,.0f}'] for i, p in enumerate(tp, 1)]
            t2 = Table(data, colWidths=[30, 180, 70, 110, 90])
            t2.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#F59E0B')),
                                    ('GRID', (0, 0), (-1, -1), .5, colors.grey), ('ALIGN', (2, 0), (4, -1), 'RIGHT')]))
            els += [Paragraph('Top Products', styl['Heading2']), t2]
        SimpleDocTemplate(buf, pagesize=A4, topMargin=40, bottomMargin=40).build(els)
        buf.seek(0)
        return send_file(buf, mimetype='application/pdf', as_attachment=True,
                         download_name=f'report_{d1}_{d2}.pdf')
    except ImportError:
        flash('Run: pip install reportlab', 'error')
    except Exception:
        flash('Could not create the PDF.', 'error')
    return redirect(url_for('reports'))


# ═══════════════════ staff / Logs / performance ═══════════════════
def get_staff_recommendation():
    be = bf('branch_id')
    avg = db().execute(f'''SELECT AVG(t.c) FROM (SELECT COUNT(*) AS c FROM sales
                           WHERE created_at >= DATE_SUB(CURDATE(), INTERVAL 30 DAY) {be}
                           GROUP BY DATE(created_at)) t''').fetchone()[0] or 0
    cnt = db().execute(f"SELECT COUNT(*) FROM users u WHERE u.active=1 AND u.role<>'admin' {ubf('u')}").fetchone()[0]
    rec = max(1, round(avg / 20))
    if cnt < rec:
        status, msg = 'increase', f'Based on {avg:.0f} average daily transactions you need {rec} staff. Hire {rec - cnt} more.'
    elif cnt > rec + 2:
        status, msg = 'reduce', f'You have {cnt} staff for {avg:.0f} daily transactions. You can reduce by {cnt - rec} to save costs.'
    else:
        status, msg = 'optimal', f'Your {cnt} staff is right for {avg:.0f} daily transactions. No change needed.'
    return {'status': status, 'message': msg, 'current': cnt, 'recommended': rec, 'avg_txns': round(avg, 1)}


@app.route('/staff')
def staff():
    c, bu, be = db(), ubf('u'), bf('branch_id')
    rows = c.execute(f'''
        SELECT u.id, u.full_name, u.role, u.active, b.name AS branch_name,
          COALESCE((SELECT sal.amount FROM salaries sal WHERE sal.user_id=u.id AND sal.`month`=DATE_FORMAT(NOW(),'%Y-%m')),0) AS salary,
          COALESCE((SELECT sal.paid FROM salaries sal WHERE sal.user_id=u.id AND sal.`month`=DATE_FORMAT(NOW(),'%Y-%m')),0) AS salary_paid,
          (SELECT COUNT(DISTINCT DATE(ss.login_at)) FROM user_sessions ss WHERE ss.user_id=u.id
             AND ss.login_at >= DATE_FORMAT(CURDATE(),'%Y-%m-01')) AS logs_days,
          EXISTS(SELECT 1 FROM user_sessions s WHERE s.user_id=u.id AND {ACTIVE_SQL}) AS is_online
        FROM users u LEFT JOIN branches b ON u.branch_id=b.id
        WHERE u.role<>'admin' {bu} ORDER BY u.full_name''').fetchall()
    sal_total = c.execute(f"SELECT COALESCE(SUM(amount),0) FROM salaries WHERE `month`=DATE_FORMAT(NOW(),'%Y-%m') {be}").fetchone()[0]
    today = c.execute(f'''SELECT COUNT(DISTINCT ss.user_id) FROM user_sessions ss JOIN users u ON ss.user_id=u.id
                          WHERE ss.login_at >= CURDATE() AND u.role<>'admin' {bu}''').fetchone()[0]
    return render_template('staff.html', staff_list=rows, branches=branch_list(),
                           recommendation=get_staff_recommendation(), salary_total=sal_total,
                           logs_today=today)


@app.route('/staff/salary/set', methods=['POST'])
def set_salary():
    uid = inum('user_id')
    u = db().execute('SELECT branch_id FROM users WHERE id=?', (uid,)).fetchone()
    db().execute('''INSERT INTO salaries (user_id, branch_id, amount, `month`)
                    VALUES (?,?,?,DATE_FORMAT(NOW(),'%Y-%m'))
                    ON DUPLICATE KEY UPDATE amount=VALUES(amount), branch_id=VALUES(branch_id)''',
                 (uid, u['branch_id'] if u else None, fnum('amount')))
    db().commit()
    flash('Salary set!', 'success')
    return redirect(url_for('staff'))


@app.route('/staff/salary/pay/<int:uid>', methods=['POST'])
def pay_salary(uid):
    c = db()
    who = c.execute('SELECT full_name, branch_id FROM users WHERE id=?', (uid,)).fetchone()
    sal = c.execute("SELECT amount, paid FROM salaries WHERE user_id=? AND `month`=DATE_FORMAT(NOW(),'%Y-%m')", (uid,)).fetchone()
    if not sal:
        return deny('Set a salary for this staff member first.')
    if sal['paid']:
        return deny("This month's salary was already paid.")
    c.execute("UPDATE salaries SET paid=1, paid_at=NOW() WHERE user_id=? AND `month`=DATE_FORMAT(NOW(),'%Y-%m')", (uid,))
    c.execute('INSERT INTO expenses (branch_id, category, description, amount, recorded_by) VALUES (?,?,?,?,?)',
              (who['branch_id'], 'Salaries', f'Salary - {who["full_name"]}', sal['amount'], session['user_id']))
    c.commit()
    flash('Salary paid and recorded as an expense!', 'success')
    return redirect(url_for('staff'))


def worked_seconds(spans):
    total, cs, ce = 0, None, None
    for s, e in sorted(spans):
        if ce is None or s > ce:
            if ce is not None:
                total += (ce - cs).total_seconds()
            cs, ce = s, e
        elif e > ce:
            ce = e
    return int(max(0, total + ((ce - cs).total_seconds() if ce is not None else 0)))


@app.route('/staff/logs/report')
def logs_report():
    now = datetime.now()
    month = request.args.get('month', now.strftime('%Y-%m'))[:7]
    first, c = month + '-01', db()
    rows = c.execute(f'''
        SELECT s.user_id, u.full_name, b.name AS branch_name, DATE(s.login_at) AS `day`, s.login_at, s.end_reason,
               COALESCE(s.logout_at, s.last_seen) AS ended_at, {ACTIVE_SQL} AS is_active
        FROM user_sessions s JOIN users u ON s.user_id=u.id LEFT JOIN branches b ON u.branch_id=b.id
        WHERE {mr('s.login_at')} {ubf('u')} ORDER BY s.login_at''', (first, first)).fetchall()
    online = online_users() if session['role'] == 'admin' else []
    fmt, days = '%Y-%m-%d %H:%M:%S', {}
    for r in rows:
        d = days.setdefault((r['user_id'], r['day']), {
            'date': r['day'], 'full_name': r['full_name'], 'branch_name': r['branch_name'] or '—',
            'check_in': r['login_at'], 'last_end': '', 'reason': None, 'active': False, 'spans': []})
        d['spans'].append((_datetime.strptime(r['login_at'], fmt), _datetime.strptime(r['ended_at'], fmt)))
        d['active'] = d['active'] or bool(r['is_active'])
        if r['ended_at'] >= d['last_end']:
            d['last_end'], d['reason'] = r['ended_at'], r['end_reason']
    recs = []
    for d in days.values():
        secs = worked_seconds(d['spans'])
        h, m = divmod(secs // 60, 60)
        status = 'Active' if d['active'] else ('Logged out' if d['reason'] == 'logout' else 'Timed out')
        recs.append({'date': d['date'], 'full_name': d['full_name'], 'branch_name': d['branch_name'],
                     'check_in': d['check_in'], 'check_out': None if d['active'] else d['last_end'],
                     'hours': f'{h}h {m:02d}m', 'status': status, 'secs': secs})
    recs.sort(key=lambda x: x['full_name'])
    recs.sort(key=lambda x: x['date'], reverse=True)
    today_rows = [x for x in recs if x['date'] == now.strftime('%Y-%m-%d')]
    th, tm = divmod(sum(x['secs'] for x in today_rows) // 60, 60)
    return render_template('attendance.html', records=recs, month=month, online=online,
                           today_present=len(today_rows), today_hours=f'{th}h {tm:02d}m')


@app.route('/staff/performance')
def staff_performance():
    month = request.args.get('month', datetime.now().strftime('%Y-%m'))[:7]
    first, bs = month + '-01', bf('s.branch_id')
    rows = db().execute(f'''
        SELECT u.id, u.full_name, u.role, b.name AS branch_name,
          (SELECT COUNT(*) FROM sales s WHERE s.user_id=u.id AND {mr('s.created_at')} {bs}) AS total_sales,
          (SELECT COALESCE(SUM(s.total_amount),0) FROM sales s WHERE s.user_id=u.id AND {mr('s.created_at')} {bs}) AS total_revenue,
          (SELECT COUNT(DISTINCT DATE(ss.login_at)) FROM user_sessions ss WHERE ss.user_id=u.id AND {mr('ss.login_at')}) AS days_present,
          COALESCE((SELECT sal.amount FROM salaries sal WHERE sal.user_id=u.id AND sal.`month`=?),0) AS salary
        FROM users u LEFT JOIN branches b ON u.branch_id=b.id
        WHERE u.role<>'admin' AND u.active=1 {ubf('u')} ORDER BY total_revenue DESC''',
        (first, first, first, first, first, first, month)).fetchall()
    return render_template('staff_performance.html', performance=rows, month=month)


# ═══════════════════ branch overview / mobile money / api ═══════════════════
@app.route('/branch/overview')
def branch_overview():
    c, stats = db(), []
    for b in branch_list():
        i = b['id']
        ts = c.execute('SELECT COALESCE(SUM(total_amount),0) AS revenue, COUNT(*) AS transactions FROM sales '
                       'WHERE branch_id=? AND created_at >= CURDATE()', (i,)).fetchone()
        ms = c.execute("SELECT COALESCE(SUM(total_amount),0) AS revenue, COUNT(*) AS transactions FROM sales "
                       "WHERE branch_id=? AND created_at >= DATE_FORMAT(CURDATE(),'%Y-%m-01')", (i,)).fetchone()
        me = c.execute("SELECT COALESCE(SUM(amount),0) FROM expenses WHERE branch_id=? "
                       "AND created_at >= DATE_FORMAT(CURDATE(),'%Y-%m-01')", (i,)).fetchone()[0]
        mc = c.execute("SELECT COALESCE(SUM(si.quantity*p.buying_price),0) FROM sale_items si JOIN sales s ON si.sale_id=s.id "
                       "JOIN products p ON si.product_id=p.id WHERE s.branch_id=? "
                       "AND s.created_at >= DATE_FORMAT(CURDATE(),'%Y-%m-01')", (i,)).fetchone()[0]
        gross = ms['revenue'] - mc
        stats.append({'branch': dict(b), 'today_revenue': ts['revenue'], 'today_txns': ts['transactions'],
                      'month_revenue': ms['revenue'], 'month_txns': ms['transactions'], 'month_expenses': me,
                      'gross_profit': gross, 'net_profit': gross - me,
                      'staff_count': c.execute("SELECT COUNT(*) FROM users WHERE branch_id=? AND active=1 AND role<>'admin'", (i,)).fetchone()[0],
                      'low_stock': c.execute('SELECT COUNT(*) FROM products WHERE branch_id=? AND stock_qty<=min_stock AND active=1', (i,)).fetchone()[0]})
    totals = {k: sum(x[v] for x in stats) for k, v in (
        ('today_revenue', 'today_revenue'), ('month_revenue', 'month_revenue'), ('month_expenses', 'month_expenses'),
        ('net_profit', 'net_profit'), ('staff', 'staff_count'), ('low_stock', 'low_stock'))}
    weekly = c.execute(f'''SELECT DATE(s.created_at) AS `day`, b.name AS branch_name, COALESCE(SUM(s.total_amount),0) AS total
                           FROM sales s JOIN branches b ON s.branch_id=b.id
                           WHERE s.created_at >= DATE_SUB(CURDATE(), INTERVAL 6 DAY) {bf('s.branch_id')}
                           GROUP BY DATE(s.created_at), b.name ORDER BY `day`''').fetchall()
    debtors = c.execute(f'''SELECT cu.*, b.name AS branch_name FROM customers cu LEFT JOIN branches b ON cu.branch_id=b.id
                            WHERE cu.debit_balance>0 {bf('cu.branch_id')} ORDER BY cu.debit_balance DESC LIMIT 10''').fetchall()
    return render_template('branch_overview.html', branch_stats=stats, totals=totals,
                           best=max(stats, key=lambda x: x['month_revenue'], default=None),
                           weekly=weekly, debtors=debtors)


@app.route('/mobile_money')
def mobile_money():
    today = datetime.now().strftime('%Y-%m-%d')
    d1, d2, prov = request.args.get('from', today), request.args.get('to', today), request.args.get('provider', '')[:40]
    bm, pf, params = bf('m.branch_id'), '', [d1, d2]
    if prov:
        pf = 'AND m.provider=?'
        params.append(prov)
    c = db()
    txns = c.execute(f'''SELECT m.*, b.name AS branch_name, u.full_name AS recorded_by_name
                         FROM mobile_money_transactions m LEFT JOIN branches b ON m.branch_id=b.id
                         LEFT JOIN users u ON m.recorded_by=u.id
                         WHERE {dr('m.created_at')} {bm} {pf} ORDER BY m.created_at DESC''', params).fetchall()
    agg = ("COALESCE(SUM(CASE WHEN m.`type`='credit' THEN m.amount ELSE 0 END),0) AS total_credited, "
           "COALESCE(SUM(CASE WHEN m.`type`='debit' THEN m.amount ELSE 0 END),0) AS total_debited, COUNT(*) AS `count`")
    summary = c.execute(f'SELECT m.provider, {agg} FROM mobile_money_transactions m WHERE {dr("m.created_at")} {bm} GROUP BY m.provider', (d1, d2)).fetchall()
    overall = c.execute(f'SELECT {agg} FROM mobile_money_transactions m WHERE {dr("m.created_at")} {bm}', (d1, d2)).fetchone()
    return render_template('mobile_money.html', txns=txns, summary=summary, overall=overall,
                           date_from=d1, date_to=d2, provider=prov, branches=branch_list())


@app.route('/mobile_money/add', methods=['POST'])
def add_mobile_money():
    f = request.form
    kind = f.get('type')
    branch = f.get('branch_id') or session.get('branch_id')
    if kind not in ('credit', 'debit') or not branch:
        return deny('Choose a type and a branch.')
    db().execute('''INSERT INTO mobile_money_transactions (branch_id, provider, `type`, phone_number, amount,
                    reference, description, recorded_by) VALUES (?,?,?,?,?,?,?,?)''',
                 (branch, clean_text(f.get('provider'), 40), kind, clean_text(f.get('phone_number'), 40),
                  fnum('amount', lo=0.01), clean_text(f.get('reference'), 80),
                  clean_text(f.get('description'), 255), session['user_id']))
    db().commit()
    flash('Transaction recorded!', 'success')
    return redirect(url_for('mobile_money'))


@app.route('/mobile_money/delete/<int:mid>', methods=['POST'])
def delete_mobile_money(mid):
    db().execute('DELETE FROM mobile_money_transactions WHERE id=?', (mid,))
    db().commit()
    flash('Transaction deleted!', 'success')
    return redirect(url_for('mobile_money'))


@app.route('/api/stats')
def api_stats():
    rows = db().execute(f'''SELECT DATE(s.created_at) AS `day`, COALESCE(SUM(s.total_amount),0) AS total FROM sales s
                            WHERE s.created_at >= DATE_SUB(CURDATE(), INTERVAL 6 DAY) {bf('s.branch_id')}
                            GROUP BY DATE(s.created_at) ORDER BY `day`''').fetchall()
    return jsonify({'sales_week': [{'day': r['day'], 'total': r['total']} for r in rows]})


@app.route('/api/branch_chart')
def api_branch_chart():
    c = db()
    return jsonify([{'name': b['name'], 'revenue': c.execute(
        "SELECT COALESCE(SUM(total_amount),0) FROM sales WHERE branch_id=? "
        "AND created_at >= DATE_FORMAT(CURDATE(),'%Y-%m-01')", (b['id'],)).fetchone()[0]} for b in branch_list()])


@app.route('/api/product/<barcode>')
def api_product(barcode):
    p = db().execute(f"SELECT * FROM products p WHERE p.barcode=? AND p.active=1 {bf('p.branch_id')}", (barcode[:80],)).fetchone()
    if p:
        return jsonify({'found': True, 'id': p['id'], 'name': p['name'], 'price': p['selling_price'],
                        'stock': p['stock_qty'], 'unit': p['unit']})
    return jsonify({'found': False})

import features
features.register(app, globals())

import teams
teams.register(app, globals())
import analytics
analytics.register(app, globals())
# ═══════════════════ start ═══════════════════
if __name__ == '__main__':
    print('=' * 50 + '\n  NODDY STORE POS\n' + '=' * 50)
    init_db()
    run_migrations()
    gm = all([config.GMAIL_CLIENT_ID, config.GMAIL_CLIENT_SECRET, config.GMAIL_REFRESH_TOKEN, config.GMAIL_SENDER])
    print('  Email sending:', 'Gmail API' if gm else ('Brevo' if config.BREVO_API_KEY else
          'NOT CONFIGURED - codes are only printed in this log'))
    try:                                   # shows in the log whether data survives restarts
        _c = get_db()
        _n = lambda t: _c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]
        print(f'  Database "{_c.execute("SELECT DATABASE()").fetchone()[0]}": {_n("businesses")} businesses, '
              f'{_n("users")} users, {_n("branches")} branches, {_n("products")} products, {_n("sales")} sales')
        _c.close()
    except Exception as e:
        print('  Database check failed:', repr(e))
    print('\nOpen: http://localhost:5001\n')
    try:
        from waitress import serve
        serve(app, host='0.0.0.0', port=5001, threads=8)
    except ImportError:
        print('  WARNING: waitress is not installed. Add it to requirements.txt.')
        app.run(host='0.0.0.0', port=5001, debug=False, threaded=True)