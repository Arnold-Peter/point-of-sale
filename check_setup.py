"""Checks that every file is in place and every page can be drawn. Run:  python check_setup.py"""
import os
import py_compile
import sys
import traceback

ROOT = os.path.dirname(os.path.abspath(__file__))
os.environ['NODDY_SKIP_DB'] = '1'   
OK, BAD = '  OK   ', '  FAIL '
problems = []


def say(good, text):
    print((OK if good else BAD) + text)
    if not good:
        problems.append(text)


def read(path):
    try:
        with open(os.path.join(ROOT, path), encoding='utf-8') as f:
            return f.read()
    except OSError:
        return ''


print('\n1. Files')
py = ['app.py', 'auth.py', 'config.py', 'database.py', 'mailer.py', 'migrations.py', 'security.py','features.py','teams.py','analytics.py']
tpl = ['base.html', 'auth_base.html', '_icons.html', '_components.html', 'login.html', 'signup.html',
       'verify_email.html', 'forgot_password.html', 'reset_password.html', 'account.html', 'platform.html',
       'dashboard.html', 'pos.html', 'users.html', 'customers.html', 'sale_detail.html', 'stock.html',
       'reports.html', 'expenses.html', 'branch_overview.html', 'staff.html', 'staff_performance.html',
       'attendance.html', 'products.html', 'edit_product.html', 'categories.html', 'departments.html',
       'branches.html', 'sales.html', 'mobile_money.html','requests.html','permissions.html','roles.html', 'groups.html', 'tasks.html','analytics.html']
for f in py:
    say(os.path.exists(os.path.join(ROOT, f)), f)
for f in tpl:
    say(os.path.exists(os.path.join(ROOT, 'templates', f)), 'templates/' + f)
for f in ('activity.js', 'prefs.js'):
    say(os.path.exists(os.path.join(ROOT, 'static', f)), 'static/' + f)

print('\n2. Python syntax')
for f in py:
    try:
        py_compile.compile(os.path.join(ROOT, f), doraise=True)
        say(True, f)
    except Exception as e:
        say(False, f'{f}: {e}')

print('\n3. Are these the NEW versions?')
marks = [('app.py', 'def gate(', 'new app.py (security gate)'),
         ('app.py', 'def platform(', 'new app.py (platform page)'),
         ('mailer.py', 'GMAIL_REFRESH_TOKEN', 'mailer.py with Gmail'),
         ('config.py', 'GMAIL_CLIENT_ID', 'config.py with Gmail settings'),
         ('templates/base.html', 'csrf-token', 'base.html with security token'),
         ('templates/base.html', 'prefs.js', 'base.html with theme/language'),
         ('templates/pos.html', 'r-business', 'pos.html with business receipt'),
         ('static/activity.js', '30 * 60 * 1000', 'activity.js (30 minute idle)')]
for path, text, label in marks:
    say(text in read(path), label)

print('\n4. Settings (names only, values are never shown)')
sys.path.insert(0, ROOT)
try:
    import config
    say(bool(config.SECRET_KEY), 'SECRET_KEY is set' + ('' if config.SECRET_KEY else '  (set it in Render -> Environment)'))
    gm = all([config.GMAIL_CLIENT_ID, config.GMAIL_CLIENT_SECRET, config.GMAIL_REFRESH_TOKEN, config.GMAIL_SENDER])
    way = 'Gmail API' if gm else ('Brevo' if config.BREVO_API_KEY else ('SMTP' if config.SMTP_HOST else 'NONE (codes are only printed in the log)'))
    print(f'  INFO  Verification emails will use: {way}')
    if not gm:
        print('  WARN  Gmail variables are missing on this computer. That is fine here; they must exist on Render.')
    if getattr(config, 'MYSQL_PASSWORD', '') and not os.environ.get('MYSQL_PASSWORD'):
        print('  WARN  Your database password is written in config.py (visible in GitHub). Move it to Render -> Environment.')
except Exception:
    say(False, 'config.py could not be loaded')
    traceback.print_exc()

print('\n5. Pages draw without errors (no database needed)')
try:
    from app import app
    from flask import render_template, session
except Exception:
    say(False, 'app.py could not be imported')
    traceback.print_exc()
    sys.exit(1)

bad = 0
for name in app.jinja_env.list_templates():
    try:
        app.jinja_env.get_template(name)
    except Exception as e:
        bad += 1
        say(False, f'syntax error in {name}: {e}')
if not bad:
    say(True, 'all templates have valid syntax')

branch = {'id': 1, 'name': 'Main Branch', 'location': 'Dar es Salaam'}
sale = {'receipt_no': 'RCP-1', 'cashier': 'Test', 'branch_name': 'Main', 'total_amount': 5000,
        'payment_type': 'cash', 'created_at': '2026-12-01 10:00:00', 'paid_amount': 6000,
        'change_amount': 1000, 'notes': '', 'customer_name': None}
prod = {'id': 1, 'name': 'Soap', 'barcode': '123', 'category_id': 1, 'selling_price': 1500, 'stock_qty': 8,
        'unit': 'pcs', 'cat_name': 'Home', 'min_stock': 5, 'branch_name': 'Main'}
cust = {'id': 1, 'full_name': 'Asha', 'phone': '0700', 'email': 'a@b.com', 'debit_balance': 2000,
        'debit_limit': 5000, 'branch_name': 'Main', 'created_at': '2026-12-01 10:00:00'}
user = {'id': 2, 'full_name': 'Juma', 'username': 'juma', 'role': 'cashier', 'branch_id': 1, 'active': 1,
        'created_at': '2026-12-01 10:00:00', 'branch_name': 'Main', 'is_online': 1}
staff = {'id': 2, 'full_name': 'Juma', 'role': 'cashier', 'active': 1, 'branch_name': 'Main', 'salary': 0,
         'salary_paid': 0, 'logs_days': 3, 'is_online': 0}
biz_row = {'id': 2, 'name': 'Shop', 'phone': '0700', 'email': 'a@b.com', 'status': 'active',
           'created_at': '2026-12-01 10:00:00', 'owner_name': 'Asha', 'users_count': 3, 'branches_count': 1,
           'last_active': '2026-12-01 10:00:00', 'online_now': 1}
CASES = {
    'login.html': {}, 'signup.html': {'f': {}}, 'verify_email.html': {'masked': 'ab***@gmail.com'},
    'forgot_password.html': {}, 'reset_password.html': {'masked': 'ab***@gmail.com'},
    'account.html': {'biz': biz_row, 'forced': False},
    'platform.html': {'biz': {'total': 3, 'active': 2, 'pending': 1, 'suspended': 0, 'new7': 1},
                      'usr': {'total': 5, 'live': 4}, 'online': 2, 'rows': [biz_row]},
    'dashboard.html': {'revenue_today': 10000, 'cost_today': 6000, 'gross_today': 4000, 'net_today': 4000,
                       'expenses_today': 0, 'txns_today': 2, 'rev_change': 12.5, 'total_products': 5,
                       'total_customers': 3, 'total_staff': 2, 'debit_customers': 1, 'low_stock_items': [
                           {'name': 'Soap', 'stock_qty': 0, 'min_stock': 5, 'unit': 'pcs', 'cat_name': 'Home', 'branch_name': 'Main'}],
                       'low_stock_count': 1, 'branches': [branch], 'today': '2026-12-01',
                       'mm_today': {'total': 0, 'count': 0},
                       'recent_sales': [dict(sale, total_amount=5000)]},
    'pos.html': {'products': [prod], 'customers': [cust], 'categories': [{'id': 1, 'name': 'Home'}]},
    'users.html': {'users': [user], 'branches': [branch]},
    'customers.html': {'custs': [cust], 'branches': [branch]},
    'sale_detail.html': {'sale': sale, 'items': [{'product_name': 'Soap', 'quantity': 2, 'unit': 'pcs',
                                                  'unit_price': 1500, 'total_price': 3000}]},
    'attendance.html': {'records': [], 'month': '2026-12', 'online': [], 'today_present': 0, 'today_hours': '0h 00m'},
    'staff.html': {'staff_list': [staff], 'branches': [branch], 'salary_total': 0, 'logs_today': 1,
                   'recommendation': {'status': 'optimal', 'message': 'ok', 'current': 1, 'recommended': 1, 'avg_txns': 5}},
}
for name, ctx in CASES.items():
    try:
        with app.test_request_context('/'):
            session.update({'user_id': 1, 'username': 'admin', 'full_name': 'Test Admin', 'role': 'admin',
                            'branch_id': 1, 'branch_name': 'Main Branch', 'business_id': 1,
                            'home_business_id': 1, 'business_name': 'Test Business', 'is_super': True})
            render_template(name, **ctx)
        say(True, f'{name} draws correctly')
    except Exception as e:
        say(False, f'{name}: {type(e).__name__}: {e}')

print()
if problems:
    print(f'{len(problems)} problem(s) found. Fix the lines marked FAIL, then run this again.\n')
    sys.exit(1)
print('Everything looks good. You can deploy.\n')