import os
import traceback

from app import app
from flask import render_template, session

print('_icons.html found :', os.path.exists(os.path.join(app.root_path, 'templates', '_icons.html')))
print('activity.js found :', os.path.exists(os.path.join(app.root_path, 'static', 'activity.js')))

bad = 0
for name in app.jinja_env.list_templates():
    try:
        app.jinja_env.get_template(name)
    except Exception as e:
        bad += 1
        print(f'SYNTAX ERROR in {name}: {type(e).__name__}: {e}')
print('Template syntax: OK' if not bad else f'{bad} template(s) with syntax errors')

sale = {'receipt_no': 'RCP-1', 'cashier': 'Test', 'branch_name': 'Main',
        'total_amount': 5000, 'payment_type': 'cash', 'created_at': '2026-11-27 10:00:00'}
low = {'name': 'Soap', 'stock_qty': 0, 'min_stock': 5, 'unit': 'pcs',
       'cat_name': 'Home', 'branch_name': 'Main'}
branch = {'name': 'Main Branch', 'location': 'Dar es Salaam'}

with app.test_request_context('/'):
    session.update({'user_id': 1, 'username': 'admin', 'full_name': 'Test Admin',
                    'role': 'admin', 'branch_id': 1, 'branch_name': 'Main Branch'})
    try:
        render_template('dashboard.html',
            revenue_today=10000, cost_today=6000, gross_today=4000, net_today=4000,
            expenses_today=0, txns_today=2, total_products=5, total_customers=3,
            total_staff=2, debit_customers=1, low_stock_items=[low], low_stock_count=1,
            branches=[branch], recent_sales=[sale],
            mm_today={'total': 0, 'count': 0}, today='2026-11-27')
        print('dashboard.html renders: OK')
    except Exception:
        print('dashboard.html FAILED:')
        traceback.print_exc()