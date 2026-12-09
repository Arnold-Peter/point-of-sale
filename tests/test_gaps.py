"""Checkout, voids, money and the idle timeout. No database required."""
import time
import unittest
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pymysql
from flask import session

from app import (SESSION_IDLE_SECONDS, app, apply_void, complete_sale, datetime, may_void)
from money import money
from security import rate_clear, rate_hit, rate_over

ROOT = Path(__file__).resolve().parents[1]


class Answer:
    def __init__(self, one=None, rows=None, rowcount=1, lastrowid=1):
        self._one = one
        self._rows = [] if rows is None else rows
        self.rowcount = rowcount
        self.lastrowid = lastrowid

    def fetchone(self):
        return self._one

    def fetchall(self):
        return self._rows


class Shop:
    def __init__(self, products, customer=None):
        self.products = products
        self.customer = customer
        self.items = []
        self.sale = None
        self.committed = False
        self.rolled = False
        self.inserts = 0
        self.fail_inserts = 0
        self.stock_race = False

    def execute(self, sql, params=None):
        if 'stock_qty=stock_qty-?' in sql:
            if self.stock_race:
                return Answer(rowcount=0)
            self.products[params[1]]['stock_qty'] -= params[0]
            return Answer(rowcount=1)
        if 'FROM products' in sql:
            return Answer(self.products.get(params[0]))
        if 'FROM customers' in sql:
            cust = self.customer
            return Answer(cust if cust and cust['id'] == params[0] else None)
        if 'INSERT INTO sales' in sql:
            self.inserts += 1
            if self.inserts <= self.fail_inserts:
                raise pymysql.err.IntegrityError(1062, 'Duplicate entry')
            self.sale = params
            return Answer(lastrowid=7)
        if 'INSERT INTO sale_items' in sql:
            self.items.append(params)
            return Answer()
        if 'debit_balance=debit_balance+' in sql:
            self.customer['debit_balance'] = money(self.customer['debit_balance']) + params[0]
            return Answer()
        if 'FROM branches' in sql:
            return Answer({'name': 'Main'})
        return Answer()

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled = True


class Ledger:
    def __init__(self):
        self.sale = {'id': 1, 'status': 'completed', 'payment_type': 'credit', 'customer_id': 3,
                     'total_amount': Decimal('2000.00'), 'receipt_no': 'RCP-1'}
        self.items = [{'product_id': 9, 'quantity': 2}, {'product_id': None, 'quantity': 1}]
        self.stock = {9: 4}
        self.debit = Decimal('1500.00')
        self.rolled = False

    def execute(self, sql, params=None):
        if 'FOR UPDATE' in sql:
            return Answer(self.sale)
        if "status='void'" in sql:
            if (self.sale.get('status') or 'completed') != 'completed':
                return Answer(rowcount=0)
            self.sale['status'] = 'void'
            self.sale['void_reason'] = params[1]
            return Answer(rowcount=1)
        if 'FROM sale_items' in sql:
            return Answer(rows=self.items)
        if 'stock_qty=stock_qty+' in sql:
            self.stock[params[1]] = self.stock.get(params[1], 0) + params[0]
            return Answer()
        if 'debit_balance' in sql:
            self.debit = max(Decimal('0.00'), self.debit - params[0])
            return Answer()
        return Answer()

    def rollback(self):
        self.rolled = True

    def commit(self):
        pass


def sign_in(role='cashier', user_id=5):
    session.clear()
    session.update({'user_id': user_id, 'role': role, 'branch_id': 1, 'business_id': 1,
                    'full_name': 'Asha', 'business_name': 'Noddy Store',
                    'branch_name': 'Main', 'home_business_id': 1, 'is_super': False})


class MoneyTests(unittest.TestCase):
    def test_cents_do_not_drift(self):
        self.assertEqual(money(Decimal('0.10') + Decimal('0.20')), Decimal('0.30'))
        self.assertEqual(money('10.005'), Decimal('10.01'))
        self.assertEqual(money('10.004'), Decimal('10.00'))

    def test_json_accepts_decimal(self):
        raw = app.json.dumps({'total': Decimal('10.50')})
        self.assertIn('10.5', raw)


class CheckoutTests(unittest.TestCase):
    def products(self):
        return {
            1: {'id': 1, 'name': 'A', 'selling_price': Decimal('0.10'), 'buying_price': Decimal('0.05'),
                'stock_qty': 5, 'branch_id': 1},
            2: {'id': 2, 'name': 'B', 'selling_price': Decimal('0.20'), 'buying_price': Decimal('0.10'),
                'stock_qty': 5, 'branch_id': 1},
        }

    def test_sale_stores_cost_and_exact_total(self):
        shop = Shop(self.products())
        payload = {'cart': [{'id': 1, 'qty': 1}, {'id': 2, 'qty': 1}], 'payment_type': 'cash', 'paid_amount': '1.00'}
        with app.test_request_context('/pos/checkout'):
            sign_in()
            with patch('app.audit') as audited:
                result, err = complete_sale(shop, payload)
        self.assertIsNone(err)
        self.assertEqual(result['total'], Decimal('0.30'))
        self.assertTrue(shop.committed)
        self.assertEqual(shop.products[1]['stock_qty'], 4)
        self.assertEqual(shop.items[0][4], Decimal('0.05'))
        self.assertEqual(shop.items[1][4], Decimal('0.10'))
        self.assertEqual(shop.sale[4], Decimal('0.30'))
        audited.assert_called_once()
        self.assertEqual(audited.call_args[0][0], 'sale')

    def test_duplicate_receipt_is_retried(self):
        shop = Shop(self.products())
        shop.fail_inserts = 1
        with app.test_request_context('/'):
            sign_in()
            with patch('app.audit'):
                result, err = complete_sale(shop, {'cart': [{'id': 1, 'qty': 1}], 'payment_type': 'cash',
                                                   'paid_amount': '1'})
        self.assertIsNone(err)
        self.assertEqual(shop.inserts, 2)
        self.assertTrue(result['success'])

    def test_stock_race_rolls_back(self):
        shop = Shop(self.products())
        shop.stock_race = True
        with app.test_request_context('/'):
            sign_in()
            result, err = complete_sale(shop, {'cart': [{'id': 1, 'qty': 1}], 'payment_type': 'cash',
                                               'paid_amount': '1'})
        self.assertIsNone(result)
        self.assertIn('Insufficient stock', err)
        self.assertTrue(shop.rolled)
        self.assertFalse(shop.committed)

    def test_cash_short_and_mixed_branches(self):
        shop = Shop(self.products())
        with app.test_request_context('/'):
            sign_in()
            _, err = complete_sale(shop, {'cart': [{'id': 1, 'qty': 1}], 'payment_type': 'cash', 'paid_amount': '0.01'})
        self.assertEqual(err, 'The amount paid is less than the total.')
        shop.products[2]['branch_id'] = 2
        with app.test_request_context('/'):
            sign_in()
            _, err = complete_sale(shop, {'cart': [{'id': 1, 'qty': 1}, {'id': 2, 'qty': 1}],
                                          'payment_type': 'cash', 'paid_amount': '5'})
        self.assertIn('one branch', err)

    def test_credit_limit(self):
        cust = {'id': 8, 'debit_limit': Decimal('1.00'), 'debit_balance': Decimal('0.90')}
        shop = Shop(self.products(), cust)
        with app.test_request_context('/'):
            sign_in()
            _, err = complete_sale(shop, {'cart': [{'id': 1, 'qty': 1}, {'id': 2, 'qty': 1}],
                                          'payment_type': 'credit', 'customer_id': 8, 'paid_amount': 0})
        self.assertIn('Debit limit', err)

    def test_route_checks_out(self):
        shop = Shop(self.products())
        with patch('app.db', return_value=shop), patch('app.audit'):
            client = app.test_client()
            with client.session_transaction() as sess:
                now = time.time()
                sess.update({'user_id': 5, 'role': 'cashier', 'branch_id': 1, 'business_id': 1,
                             'full_name': 'Asha', 'business_name': 'Noddy Store', '_csrf': 'tok',
                             'last_active': now, 'last_touch': now})
            rv = client.post('/pos/checkout', json={'cart': [{'id': 1, 'qty': 1}, {'id': 2, 'qty': 1}],
                                                    'payment_type': 'cash', 'paid_amount': '1.00'},
                             headers={'X-CSRF-Token': 'tok'})
        self.assertEqual(rv.status_code, 200)
        self.assertTrue(rv.get_json()['success'])
        self.assertEqual(rv.get_json()['total'], 0.3)


class VoidTests(unittest.TestCase):
    def test_who_may_void(self):
        today = datetime.now().strftime('%Y-%m-%d')
        yesterday = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')
        with app.test_request_context('/'):
            sign_in('cashier', 5)
            self.assertTrue(may_void({'status': 'completed', 'user_id': 5, 'created_at': today + ' 09:00:00'}))
            self.assertFalse(may_void({'status': 'completed', 'user_id': 5, 'created_at': yesterday + ' 09:00:00'}))
            self.assertFalse(may_void({'status': 'completed', 'user_id': 9, 'created_at': today + ' 09:00:00'}))
            self.assertFalse(may_void({'status': 'void', 'user_id': 5, 'created_at': today + ' 09:00:00'}))
            sign_in('manager', 2)
            self.assertTrue(may_void({'status': 'completed', 'user_id': 5, 'created_at': yesterday + ' 09:00:00'}))

    def test_void_restores_stock_and_credit_once(self):
        book = Ledger()
        err, missing = apply_void(book, 1, 2, 'Wrong item')
        self.assertIsNone(err)
        self.assertEqual(missing, 1)
        self.assertEqual(book.stock[9], 6)
        self.assertEqual(book.debit, Decimal('0.00'))
        self.assertEqual(book.sale['status'], 'void')
        err, _ = apply_void(book, 1, 2, 'Again')
        self.assertEqual(err, 'This sale is already voided.')
        self.assertEqual(book.stock[9], 6)

    def test_void_form_renders(self):
        sale = {'id': 4, 'receipt_no': 'RCP-1', 'cashier': 'Asha', 'branch_name': 'Main',
                'total_amount': Decimal('1500'), 'payment_type': 'cash', 'created_at': '2026-12-09 10:00:00',
                'paid_amount': Decimal('2000'), 'change_amount': Decimal('500'), 'notes': '',
                'customer_name': None, 'status': 'completed'}
        items = [{'product_name': 'Soap', 'quantity': 1, 'total_price': Decimal('1500')}]
        with app.test_request_context('/sales/4'):
            sign_in('manager', 2)
            html = app.jinja_env.get_template('sale_detail.html').render(sale=sale, items=items, can_void=True)
        self.assertIn('Void sale', html)
        self.assertIn('/sales/4/void', html)
        sale['status'] = 'void'
        sale['void_reason'] = 'Wrong item'
        with app.test_request_context('/sales/4'):
            sign_in('manager', 2)
            html = app.jinja_env.get_template('sale_detail.html').render(sale=sale, items=items, can_void=False)
        self.assertIn('VOIDED', html)
        self.assertNotIn('Void sale', html)


class RateAndIdleTests(unittest.TestCase):
    def test_idle_is_thirty_minutes_on_server_and_page(self):
        self.assertEqual(SESSION_IDLE_SECONDS, 30 * 60)
        script = (ROOT / 'static' / 'activity.js').read_text()
        self.assertIn('30 * 60 * 1000', script)

    def test_rate_limit_is_stored(self):
        class Hits:
            def __init__(self):
                self.n = 0
                self.sql = []

            def execute(self, sql, params=None):
                self.sql.append(sql)
                if sql.startswith('INSERT'):
                    self.n += 1
                if 'COUNT' in sql:
                    n = self.n
                    return Answer((n,))
                return Answer()

            def commit(self):
                pass

            def close(self):
                pass

        box = Hits()
        with patch('database.get_db', return_value=box):
            self.assertFalse(rate_over('login:test', 2, 900))
            self.assertTrue(rate_hit('login:test', 2, 900))
            self.assertTrue(rate_hit('login:test', 2, 900))
            self.assertFalse(rate_hit('login:test', 2, 900))
            rate_clear('login:test')
        self.assertTrue(any(s.startswith('INSERT INTO rate_hits') for s in box.sql))
        self.assertTrue(any(s.startswith('DELETE FROM rate_hits WHERE bucket=?') and 'hit_at' not in s
                            for s in box.sql))

    def test_rate_limit_survives_a_database_miss(self):
        with patch('database.get_db', side_effect=RuntimeError('down')):
            self.assertTrue(rate_hit('login:memory-only', 1, 60))
            self.assertFalse(rate_hit('login:memory-only', 1, 60))
        rate_clear('login:memory-only')


if __name__ == '__main__':
    unittest.main()
