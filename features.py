"""New features, registered from app.py with:  features.register(app, globals())

 - 3 wrong passwords block that account for 15 minutes
 - people create their own account; staff requests go to the business owner
 - business join codes, and approving a request with a role and branch
 - a view-only platform page for the super admin
The older login, signup, verify_email and platform pages inside app.py are replaced here."""
import os
import secrets
import threading
import time
from html import escape
from types import SimpleNamespace

from flask import flash, redirect, render_template, request, session, url_for

LOCK_ATTEMPTS = 3            # wrong passwords allowed
LOCK_MINUTES = 15            # how long the account stays blocked
JOIN_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'

_fail, _locked, _L = {}, {}, threading.Lock()


def lock_left(key):
    """Seconds this account is still blocked (0 = not blocked)."""
    with _L:
        t = _locked.get(key)
        if t and t > time.time():
            return int(t - time.time()) + 1
        _locked.pop(key, None)
        return 0


def record_fail(key):
    """Counts a wrong password. Returns how many attempts are left (0 = now blocked)."""
    now = time.time()
    with _L:
        if len(_fail) > 5000:
            for k in [k for k, q in _fail.items() if not q or now - q[-1] > LOCK_MINUTES * 60]:
                _fail.pop(k, None)
        q = [x for x in _fail.get(key, []) if now - x < LOCK_MINUTES * 60]
        q.append(now)
        if len(q) >= LOCK_ATTEMPTS:
            _locked[key] = now + LOCK_MINUTES * 60
            _fail.pop(key, None)
            return 0
        _fail[key] = q
        return LOCK_ATTEMPTS - len(q)


def clear_fail(key):
    with _L:
        _fail.pop(key, None)
        _locked.pop(key, None)


def new_join_code(conn):
    while True:
        code = ''.join(secrets.choice(JOIN_ALPHABET) for _ in range(8))
        if not conn.execute('SELECT 1 FROM businesses WHERE join_code=?', (code,)).fetchone():
            return code


def register(app, G):
    H = SimpleNamespace(**{k: v for k, v in G.items() if not k.startswith('__')})
    db, _i, deny, audit = H.db, H._i, H.deny, H.audit

    def notify(to, subject, lines):
        body = ''.join(f'<p>{escape(l)}</p>' for l in lines)
        html = (f'<div style="font-family:Segoe UI,Arial,sans-serif;max-width:480px;margin:auto;padding:24px">'
                f'<h2 style="margin:0 0 12px">{escape(subject)}</h2>{body}'
                f'<p style="color:#64748b;font-size:12px">Noddy Store POS</p></div>')
        H.send_email(to, subject + ' - Noddy Store POS', html, '\n'.join(lines))

    # ───────────── sign in: 3 wrong passwords = blocked ─────────────
    def login():
        if 'user_id' in session:
            return redirect(url_for('dashboard'))
        note = session.pop('notice', None)
        if note:
            flash(note, 'error')
        if request.method == 'POST':
            ident = request.form.get('username', '').strip()[:190]
            pw = request.form.get('password', '')[:200]
            k_id, k_ip = 'acct:' + ident.lower(), 'login:ip:' + H.client_ip()
            left = lock_left(k_id)
            if left or H.rate_over(k_ip, 30, 900):
                mins = max(1, -(-left // 60)) if left else LOCK_MINUTES
                flash(f'Too many wrong passwords. This account is blocked for {mins} more '
                      f'minute{"s" if mins != 1 else ""}. Please try again later.', 'error')
                return render_template('login.html')
            user, status = H.verify_user(ident, pw)
            if status == 'bad':
                H.rate_hit(k_ip, 30, 900)
                remaining = record_fail(k_id)
                if remaining:
                    flash(f'Invalid username or password. {remaining} attempt{"s" if remaining != 1 else ""} '
                          f'left before this account is blocked for {LOCK_MINUTES} minutes.', 'error')
                else:
                    flash(f'Too many wrong passwords. This account is now blocked for {LOCK_MINUTES} minutes.', 'error')
            elif status == 'unverified':
                session['pending_email'] = user['email']
                if H.rate_hit('resend:' + user['email'], 5, 3600):
                    H.mail_code(user['email'], 'verify', user['full_name'])
                flash('Please verify your email first. We sent you a new code.', 'success')
                return redirect(url_for('verify_email'))
            elif status == 'pending':
                flash('Your account is waiting for approval from the business owner. '
                      'You will get an email as soon as it is approved.', 'error')
            elif status == 'rejected':
                flash('Your request to join was declined. Please contact the business owner.', 'error')
            elif status == 'suspended':
                flash('This business account is suspended. Please contact support.', 'error')
            elif status == 'disabled':
                flash('Your account is disabled. Please contact your administrator.', 'error')
            else:
                clear_fail(k_id)
                sid = H.start_session(user)
                weak = H.password_problem(pw, user['username'], user['email'] or '')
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
                H.log_action(user['id'], user['username'], 'login')
                return redirect(url_for('pos' if user['role'] == 'cashier' else 'dashboard'))
        return render_template('login.html')

    # ───────────── sign up: new business OR join a business ─────────────
    def signup():
        if 'user_id' in session:
            return redirect(url_for('dashboard'))
        if request.method == 'GET':
            return render_template('signup.html', f={})
        f = request.form
        if not H.rate_hit('signup:' + H.client_ip(), 5, 3600):
            flash('Too many sign-up attempts. Please try again later.', 'error')
            return render_template('signup.html', f=f)
        joining = f.get('mode') == 'join'
        name = H.clean_text(f.get('full_name'), 120)
        email = f.get('email', '').strip().lower()
        phone = H.normalize_phone(f.get('phone'))
        pw, pw2 = f.get('password', ''), f.get('confirm_password', '')
        biz = H.clean_text(f.get('business_name'), 80)
        code = ''.join(ch for ch in f.get('join_code', '').upper() if ch.isalnum())
        c, errors, target = db(), [], None
        if len(name) < 2: errors.append('Enter your full name.')
        if not H.valid_email(email): errors.append('Enter a valid email address.')
        if not phone: errors.append('Enter a valid phone number, for example +255712345678.')
        if pw != pw2: errors.append('The two passwords do not match.')
        problem = H.password_problem(pw, email, name)
        if problem: errors.append(problem)
        if joining:
            if not H.rate_hit('joincode:' + H.client_ip(), 10, 3600):
                errors.append('Too many attempts. Please try again later.')
            else:
                target = c.execute("SELECT id, name FROM businesses WHERE join_code=? AND status='active'",
                                   (code,)).fetchone() if len(code) >= 6 else None
                if not target:
                    errors.append('That business code was not found. Ask the business owner for the correct code.')
        elif len(biz) < 2:
            errors.append('Enter your business name.')
        if not errors:
            ex = c.execute('''SELECT u.id, u.email_verified, u.business_id,
                              (SELECT status FROM businesses WHERE id=u.business_id) AS bstatus
                              FROM users u WHERE LOWER(u.email)=? OR LOWER(u.username)=? LIMIT 1''',
                           (email, email)).fetchone()
            if ex and ex['email_verified']:
                errors.append('This email is already registered. Sign in or reset your password.')
            elif ex and ex['bstatus'] == 'pending':        # unfinished new-business sign-up: start over
                c.execute('DELETE FROM users WHERE id=?', (ex['id'],))
                c.execute('DELETE FROM branches WHERE business_id=?', (ex['business_id'],))
                c.execute("DELETE FROM businesses WHERE id=? AND status='pending'", (ex['business_id'],))
            elif ex:                                          # unfinished join sign-up: start over
                c.execute('DELETE FROM access_requests WHERE user_id=?', (ex['id'],))
                c.execute('DELETE FROM users WHERE id=?', (ex['id'],))
        if errors:
            for e in errors:
                flash(e, 'error')
            return render_template('signup.html', f=f)
        try:
            if joining:
                c.execute('''INSERT INTO users (full_name, username, password, role, branch_id, business_id,
                             email, phone, email_verified, active, approval)
                             VALUES (?,?,?,?,?,?,?,?,0,0,'pending')''',
                          (name, email, H.hash_password(pw), 'cashier', None, target['id'], email, phone))
            else:
                bid = c.execute('INSERT INTO businesses (name, phone, email, status, join_code) VALUES (?,?,?,?,?)',
                                (biz, phone, email, 'pending', new_join_code(c))).lastrowid
                br = c.execute('INSERT INTO branches (name, location, phone, business_id) VALUES (?,?,?,?)',
                               ('Main Branch', '', phone, bid)).lastrowid
                uid = c.execute('''INSERT INTO users (full_name, username, password, role, branch_id,
                                   business_id, email, phone, email_verified, active)
                                   VALUES (?,?,?,?,?,?,?,?,0,0)''',
                                (name, email, H.hash_password(pw), 'admin', br, bid, email, phone)).lastrowid
                c.execute('UPDATE businesses SET owner_id=? WHERE id=?', (uid, bid))
            c.commit()
        except Exception:
            c.rollback()
            flash('Could not create the account. This email may already be registered.', 'error')
            return render_template('signup.html', f=f)
        H.mail_code(email, 'verify', name)
        session['pending_email'] = email
        return redirect(url_for('verify_email'))

    def verify_email():
        email = session.get('pending_email')
        if not email:
            return redirect(url_for('signup'))
        if request.method == 'POST':
            if not H.rate_hit('verify:' + H.client_ip(), 20, 900):
                flash('Too many attempts. Please wait a few minutes.', 'error')
            else:
                ok, msg = H.check_code(email, 'verify', request.form.get('code', '').strip()[:10])
                if not ok:
                    flash(msg, 'error')
                else:
                    c = db()
                    u = c.execute('SELECT id, business_id, full_name, phone, approval FROM users '
                                  'WHERE LOWER(email)=?', (email,)).fetchone()
                    joining = False
                    if u:
                        joining = u['approval'] == 'pending'
                        c.execute('UPDATE users SET email_verified=1, active=? WHERE id=?',
                                  (0 if joining else 1, u['id']))
                        if joining:
                            c.execute('INSERT INTO access_requests (user_id, business_id) VALUES (?,?)',
                                      (u['id'], u['business_id']))
                            owner = c.execute('''SELECT o.email FROM businesses b JOIN users o ON b.owner_id=o.id
                                                 WHERE b.id=?''', (u['business_id'],)).fetchone()
                            if owner and owner['email']:
                                notify(owner['email'], 'New access request',
                                       [f'{u["full_name"]} ({email}, {u["phone"] or "no phone"}) asked to join your business.',
                                        'Open Noddy Store POS, go to Requests, then choose a role and branch.'])
                        else:
                            c.execute("UPDATE businesses SET status='active' WHERE id=? AND status='pending'",
                                      (u['business_id'],))
                        c.commit()
                    session.pop('pending_email', None)
                    flash('Email verified! Your request was sent to the business owner. You will get an email '
                          'when it is approved.' if joining else 'Email verified! You can sign in now.', 'success')
                    return redirect(url_for('login'))
        return render_template('verify_email.html', masked=H.mask(email))

    # ───────────── requests (business owner) ─────────────
    def requests_page():
        c, bid = db(), _i('business_id')
        pending = c.execute('''SELECT r.id, r.created_at, u.full_name, u.email, u.phone
                               FROM access_requests r JOIN users u ON r.user_id=u.id
                               WHERE r.business_id=? AND r.status='pending' ORDER BY r.created_at''', (bid,)).fetchall()
        history = c.execute('''SELECT r.status, r.role_assigned, r.decided_at, r.note, u.full_name, u.email,
                               d.full_name AS decided_by_name, br.name AS branch_name
                               FROM access_requests r JOIN users u ON r.user_id=u.id
                               LEFT JOIN users d ON r.decided_by=d.id LEFT JOIN branches br ON r.branch_assigned=br.id
                               WHERE r.business_id=? AND r.status<>'pending'
                               ORDER BY r.decided_at DESC LIMIT 50''', (bid,)).fetchall()
        row = c.execute('SELECT join_code FROM businesses WHERE id=?', (bid,)).fetchone()
        return render_template('requests.html', pending=pending, history=history, branches=H.branch_list(),
                               join_code=row['join_code'] if row else None)

    def request_decide(rid):
        c, bid = db(), _i('business_id')
        r = c.execute('''SELECT r.id, r.user_id, u.full_name, u.email FROM access_requests r
                         JOIN users u ON r.user_id=u.id
                         WHERE r.id=? AND r.business_id=? AND r.status='pending' ''', (rid, bid)).fetchone()
        if not r:
            return deny('That request was not found or was already handled.', 404)
        action = request.form.get('action')
        if action == 'approve':
            role, branch = request.form.get('role'), request.form.get('branch_id')
            if role not in ('manager', 'cashier') or not branch:
                return deny('Choose a role and a branch before approving.')
            c.execute("UPDATE users SET role=?, branch_id=?, active=1, approval='approved' WHERE id=?",
                      (role, branch, r['user_id']))
            c.execute("""UPDATE access_requests SET status='approved', role_assigned=?, branch_assigned=?,
                         decided_by=?, decided_at=NOW() WHERE id=?""", (role, branch, session['user_id'], rid))
            c.commit()
            notify(r['email'], 'Your access was approved',
                   [f'Hello {r["full_name"]},',
                    f'The owner of {session["business_name"]} approved your account as {role}.',
                    'You can now sign in with your email and password.'])
            audit('request_approved', f'{r["email"]} as {role}')
            flash(f'{r["full_name"]} was approved as {role}.', 'success')
        elif action == 'reject':
            c.execute("UPDATE users SET approval='rejected', active=0 WHERE id=?", (r['user_id'],))
            c.execute("""UPDATE access_requests SET status='rejected', decided_by=?, decided_at=NOW()
                         WHERE id=?""", (session['user_id'], rid))
            c.commit()
            notify(r['email'], 'Your request was declined',
                   [f'Hello {r["full_name"]},',
                    f'The owner of {session["business_name"]} did not approve your request to join.'])
            audit('request_rejected', r['email'])
            flash('Request declined.', 'success')
        else:
            return deny('Unknown action.')
        return redirect(url_for('requests_page'))

    def join_code_new():
        c = db()
        c.execute('UPDATE businesses SET join_code=? WHERE id=?', (new_join_code(c), _i('business_id')))
        c.commit()
        audit('join_code_changed')
        flash('A new business code was created. The old one no longer works.', 'success')
        return redirect(url_for('requests_page'))

    # ───────────── platform page: view only ─────────────
    def platform():
        c = db()
        biz = c.execute('''SELECT COUNT(*) AS total,
            COALESCE(SUM(status='active'),0) AS active, COALESCE(SUM(status='pending'),0) AS pending,
            COALESCE(SUM(status='suspended'),0) AS suspended,
            COALESCE(SUM(created_at >= DATE_SUB(NOW(), INTERVAL 7 DAY)),0) AS new7 FROM businesses''').fetchone()
        usr = c.execute('SELECT COUNT(*) AS total, COALESCE(SUM(email_verified=1 AND active=1),0) AS live '
                        'FROM users').fetchone()
        online = c.execute(f'''SELECT COUNT(DISTINCT s.user_id) FROM user_sessions s
                               WHERE s.logout_at IS NULL
                               AND s.last_seen >= DATE_SUB(NOW(), INTERVAL {H.IDLE_SECONDS} SECOND)''').fetchone()[0]
        pending_total = c.execute("SELECT COUNT(*) FROM access_requests WHERE status='pending'").fetchone()[0]
        rows = c.execute(f'''
            SELECT b.id, b.name, b.phone, b.email, b.status, b.created_at, o.full_name AS owner_name,
              (SELECT COUNT(*) FROM users u WHERE u.business_id=b.id) AS users_count,
              (SELECT COUNT(*) FROM branches br WHERE br.business_id=b.id) AS branches_count,
              (SELECT COUNT(*) FROM access_requests r WHERE r.business_id=b.id AND r.status='pending') AS pending_count,
              (SELECT MAX(s.last_seen) FROM user_sessions s JOIN users u2 ON s.user_id=u2.id
               WHERE u2.business_id=b.id) AS last_active,
              (SELECT COUNT(DISTINCT s.user_id) FROM user_sessions s JOIN users u3 ON s.user_id=u3.id
               WHERE u3.business_id=b.id AND s.logout_at IS NULL
                 AND s.last_seen >= DATE_SUB(NOW(), INTERVAL {H.IDLE_SECONDS} SECOND)) AS online_now
            FROM businesses b LEFT JOIN users o ON b.owner_id=o.id ORDER BY b.created_at DESC''').fetchall()
        people = c.execute('''
            SELECT u.id, u.full_name, u.email, u.phone, u.role, u.active, u.approval, u.email_verified,
                   u.created_at, b.name AS business_name, br.name AS branch_name,
                   (SELECT MAX(s.last_seen) FROM user_sessions s WHERE s.user_id=u.id) AS last_active
            FROM users u LEFT JOIN businesses b ON u.business_id=b.id LEFT JOIN branches br ON u.branch_id=br.id
            ORDER BY u.created_at DESC LIMIT 500''').fetchall()
        return render_template('platform.html', biz=biz, usr=usr, online=online, rows=rows,
                               people=people, pending_total=pending_total)

    def inject_owner_data():
        if session.get('role') != 'admin' or 'user_id' not in session or os.environ.get('NODDY_SKIP_DB'):
            return {}
        try:
            c, bid = db(), _i('business_id')
            n = c.execute("SELECT COUNT(*) FROM access_requests WHERE business_id=? AND status='pending'",
                          (bid,)).fetchone()[0]
            return {'pending_requests': n}
        except Exception:
            return {}

    # ───────────── hook everything into the app ─────────────
    H.ROLE_RULES.update({e: H.OWNER for e in ('requests_page', 'request_decide', 'join_code_new')})
    app.add_url_rule('/requests', 'requests_page', requests_page)
    app.add_url_rule('/requests/<int:rid>/decide', 'request_decide', request_decide, methods=['POST'])
    app.add_url_rule('/account/join-code', 'join_code_new', join_code_new, methods=['POST'])
    app.context_processor(inject_owner_data)
    app.view_functions['login'] = login
    app.view_functions['signup'] = signup
    app.view_functions['verify_email'] = verify_email
    app.view_functions['platform'] = platform
    for ep in ('platform_status', 'platform_switch', 'platform_exit'):
        app.view_functions[ep] = lambda **kw: deny('Accounts are view-only for the super admin.', 403)