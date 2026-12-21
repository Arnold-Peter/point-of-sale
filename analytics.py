"""Part 3: Analytics page with labelled charts, and Inventory Levels filters by date added and sold.
Registered from app.py with:  analytics.register(app, globals())"""
import calendar
from datetime import date, timedelta
from types import SimpleNamespace

from flask import jsonify, render_template, request

import teams

MAX_POINTS = 400
BUCKET = {                      # how a timestamp is grouped (no % signs, so it is safe in every query)
    'hour': "CONCAT(LPAD(HOUR({c}),2,'0'),':00')",
    'day': "DATE({c})",
    'week': "DATE_SUB(DATE({c}), INTERVAL WEEKDAY({c}) DAY)",
    'month': "CONCAT(YEAR({c}),'-',LPAD(MONTH({c}),2,'0'))",
    'year': "CAST(YEAR({c}) AS CHAR)",
}


def parse_date(s, default):
    try:
        return date.fromisoformat((s or '')[:10])
    except ValueError:
        return default


def keys_for(g, d1, d2):
    if g == 'hour':
        return [f'{h:02d}:00' for h in range(24)]
    ks = []
    if g == 'day':
        d = d1
        while d <= d2:
            ks.append(d.isoformat())
            d += timedelta(days=1)
    elif g == 'week':
        d = d1 - timedelta(days=d1.weekday())
        while d <= d2:
            ks.append(d.isoformat())
            d += timedelta(days=7)
    elif g == 'month':
        y, m = d1.year, d1.month
        while (y, m) <= (d2.year, d2.month):
            ks.append(f'{y:04d}-{m:02d}')
            m += 1
            if m == 13:
                y, m = y + 1, 1
    elif g == 'year':
        ks = [str(y) for y in range(d1.year, d2.year + 1)]
    return ks


def pretty(g, k):
    if g in ('hour', 'year'):
        return k
    if g == 'month':
        y, m = k.split('-')
        return f'{calendar.month_abbr[int(m)]} {y}'
    d = date.fromisoformat(k)
    return ('Wk ' if g == 'week' else '') + f'{d.day:02d} {calendar.month_abbr[d.month]}'


def register(app, G):
    H = SimpleNamespace(**{k: v for k, v in G.items() if not k.startswith('__')})
    db = H.db

    def branch_arg():
        b = request.args.get('branch', '')
        return int(b) if b.isdigit() and H.owns('branch', int(b)) else 0

    def scopes(branch):
        bs, be, bp = H.bf('s.branch_id'), H.bf('e.branch_id'), H.bf('p.branch_id')
        if branch:
            bs += f' AND s.branch_id={branch}'
            be += f' AND e.branch_id={branch}'
            bp += f' AND p.branch_id={branch}'
        return bs, be, bp

    def series(g, d1, d2, bs, be):
        c, a, b = db(), d1.isoformat(), d2.isoformat()
        ks, ke = BUCKET[g].format(c='s.created_at'), BUCKET[g].format(c='e.created_at')
        rng_s, rng_e = H.dr('s.created_at'), H.dr('e.created_at')

        def agg(sql):
            out = {}
            for r in c.execute(sql, (a, b)).fetchall():
                out[str(r['k'])[:10] if g in ('day', 'week') else str(r['k'])] = r
            return out

        sales = agg(f'SELECT {ks} AS k, COALESCE(SUM(s.total_amount),0) AS v, COUNT(*) AS n '
                    f'FROM sales s WHERE {rng_s} {bs} GROUP BY k')
        cost = agg(f'SELECT {ks} AS k, COALESCE(SUM(si.quantity*p.buying_price),0) AS v '
                   f'FROM sale_items si JOIN sales s ON si.sale_id=s.id JOIN products p ON si.product_id=p.id '
                   f'WHERE {rng_s} {bs} GROUP BY k')
        exp = agg(f'SELECT {ke} AS k, COALESCE(SUM(e.amount),0) AS v FROM expenses e '
                  f'WHERE {rng_e} {be} GROUP BY k')
        keys = keys_for(g, d1, d2)
        out = {'labels': [pretty(g, k) for k in keys], 'revenue': [], 'cost': [], 'expenses': [],
               'gross': [], 'net': [], 'txns': []}
        for k in keys:
            rev = float(sales[k]['v']) if k in sales else 0.0
            cst = float(cost[k]['v']) if k in cost else 0.0
            ex = float(exp[k]['v']) if k in exp else 0.0
            out['revenue'].append(rev)
            out['cost'].append(cst)
            out['expenses'].append(ex)
            out['gross'].append(rev - cst)
            out['net'].append(rev - cst - ex)
            out['txns'].append(int(sales[k]['n']) if k in sales else 0)
        out['totals'] = {k: sum(out[k]) for k in ('revenue', 'cost', 'expenses', 'gross', 'net', 'txns')}
        return out

    def api_analytics():
        today = H.datetime.now().date()
        g = request.args.get('g', 'day')
        g = g if g in ('day', 'week', 'month', 'year') else 'day'
        d1 = parse_date(request.args.get('from'), today - timedelta(days=29))
        d2 = parse_date(request.args.get('to'), today)
        if d1 > d2:
            d1, d2 = d2, d1
        if (d2 - d1).days > 3700:
            d1 = d2 - timedelta(days=3700)
        if len(keys_for(g, d1, d2)) > MAX_POINTS:
            return jsonify({'error': 'That range has too many points. Choose weekly, monthly or yearly, '
                                     'or a shorter range.'}), 400
        c, branch = db(), branch_arg()
        bs, be, bp = scopes(branch)
        a, b = d1.isoformat(), d2.isoformat()
        out = series(g, d1, d2, bs, be)
        out.update({'granularity': g, 'from': a, 'to': b})

        rows = c.execute(f'''SELECT p.name, COALESCE(SUM(si.quantity),0) AS qty,
                             COALESCE(SUM(si.total_price),0) AS revenue,
                             COALESCE(SUM(si.total_price - si.quantity*p.buying_price),0) AS profit
                             FROM sale_items si JOIN sales s ON si.sale_id=s.id JOIN products p ON si.product_id=p.id
                             WHERE {H.dr('s.created_at')} {bs} GROUP BY p.id, p.name LIMIT 5000''', (a, b)).fetchall()

        def top(key):
            ranked = sorted(rows, key=lambda r: float(r[key]), reverse=True)[:10]
            return [{'name': r['name'], 'value': float(r[key])} for r in ranked if float(r[key]) != 0]

        out['top_qty'], out['top_revenue'], out['top_profit'] = top('qty'), top('revenue'), top('profit')
        out['categories'] = [{'name': r['name'], 'value': float(r['value'])} for r in c.execute(
            f'''SELECT COALESCE(c.name,'Uncategorised') AS name, SUM(si.total_price) AS value
                FROM sale_items si JOIN sales s ON si.sale_id=s.id JOIN products p ON si.product_id=p.id
                LEFT JOIN categories c ON p.category_id=c.id
                WHERE {H.dr('s.created_at')} {bs} GROUP BY name ORDER BY value DESC LIMIT 8''', (a, b)).fetchall()]
        out['payments'] = [{'name': r['name'], 'value': float(r['value'])} for r in c.execute(
            f'''SELECT s.payment_type AS name, SUM(s.total_amount) AS value FROM sales s
                WHERE {H.dr('s.created_at')} {bs} GROUP BY s.payment_type''', (a, b)).fetchall()]
        out['low_stock'] = [{'name': r['name'], 'stock': int(r['stock_qty']), 'min': int(r['min_stock'])}
                            for r in c.execute(
            f'''SELECT p.name, p.stock_qty, p.min_stock FROM products p WHERE p.active=1 {bp}
                ORDER BY (p.stock_qty - p.min_stock) ASC, p.stock_qty ASC LIMIT 10''').fetchall()]

        out['product'] = None
        pid = request.args.get('product', '')
        if pid.isdigit() and H.owns('product', int(pid)):
            name = c.execute('SELECT name FROM products WHERE id=?', (int(pid),)).fetchone()['name']
            kk = BUCKET[g].format(c='s.created_at')
            got = {}
            for r in c.execute(f'''SELECT {kk} AS k, SUM(si.quantity) AS qty, SUM(si.total_price) AS rev
                                   FROM sale_items si JOIN sales s ON si.sale_id=s.id
                                   WHERE si.product_id=? AND {H.dr('s.created_at')} {bs} GROUP BY k''',
                               (int(pid), a, b)).fetchall():
                got[str(r['k'])[:10] if g in ('day', 'week') else str(r['k'])] = r
            keys = keys_for(g, d1, d2)
            out['product'] = {'name': name,
                              'qty': [int(got[k]['qty']) if k in got else 0 for k in keys],
                              'revenue': [float(got[k]['rev']) if k in got else 0.0 for k in keys]}
        return jsonify(out)

    def api_period():
        typ, val = request.args.get('type', 'day'), (request.args.get('value') or '').strip()
        try:
            if typ == 'day':
                d1 = d2 = date.fromisoformat(val[:10])
                sub, sub_label, title = 'hour', 'Hour of the day', d1.isoformat()
            elif typ == 'week':
                d = date.fromisoformat(val[:10])
                d1 = d - timedelta(days=d.weekday())
                d2 = d1 + timedelta(days=6)
                sub, sub_label, title = 'day', 'Day', f'week {d1.isoformat()} to {d2.isoformat()}'
            elif typ == 'month':
                y, m = int(val[:4]), int(val[5:7])
                d1, d2 = date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])
                sub, sub_label, title = 'day', 'Day', f'{calendar.month_name[m]} {y}'
            elif typ == 'year':
                y = int(val[:4])
                d1, d2 = date(y, 1, 1), date(y, 12, 31)
                sub, sub_label, title = 'month', 'Month', str(y)
            else:
                raise ValueError
            if not 2000 <= d1.year <= 2100:
                raise ValueError
        except (ValueError, IndexError):
            return jsonify({'error': 'Choose a valid day, week, month or year.'}), 400
        bs, be, _bp = scopes(branch_arg())
        out = series(sub, d1, d2, bs, be)
        out.update({'title': title, 'sub_label': sub_label, 'type': typ})
        return jsonify(out)

    def analytics_page():
        products = db().execute(f"SELECT p.id, p.name FROM products p WHERE p.active=1 {H.bf('p.branch_id')} "
                                f"ORDER BY p.name").fetchall()
        return render_template('analytics.html', today=H.datetime.now().strftime('%Y-%m-%d'),
                               products=products, branches=H.branch_list())

    # ───────────── Inventory Levels with date filters ─────────────
    def stock():
        c, today = db(), H.datetime.now().date()
        a = request.args
        flt = {k: (a.get(k) or '').strip()[:10] for k in ('added_from', 'added_to', 'sold_from', 'sold_to')}
        for k in list(flt):
            if flt[k]:
                try:
                    date.fromisoformat(flt[k])
                except ValueError:
                    flt[k] = ''
        flt['q'] = (a.get('q') or '').strip()[:80]
        br = a.get('branch', '')
        flt['branch'] = int(br) if br.isdigit() and H.owns('branch', int(br)) else ''
        bp, bs = H.bf('p.branch_id'), H.bf('s.branch_id')

        where, params = '', []
        if flt['added_from']:
            where += ' AND p.created_at >= ?'
            params.append(flt['added_from'])
        if flt['added_to']:
            where += ' AND p.created_at < DATE_ADD(?, INTERVAL 1 DAY)'
            params.append(flt['added_to'])
        if flt['q']:
            where += ' AND (p.name LIKE ? OR p.barcode LIKE ?)'
            params += ['%' + flt['q'] + '%'] * 2
        if flt['branch']:
            where += ' AND p.branch_id=?'
            params.append(flt['branch'])
        sold_range = bool(flt['sold_from'] or flt['sold_to'])
        s_from, s_to = flt['sold_from'] or '1970-01-01', flt['sold_to'] or today.isoformat()
        sold_sql = ('(SELECT COALESCE(SUM(si.quantity),0) FROM sale_items si JOIN sales s ON si.sale_id=s.id '
                    'WHERE si.product_id=p.id AND s.created_at >= ? AND s.created_at < DATE_ADD(?, INTERVAL 1 DAY))')
        last_sql = ('(SELECT MAX(s.created_at) FROM sale_items si JOIN sales s ON si.sale_id=s.id '
                    'WHERE si.product_id=p.id)')
        sql = f'''SELECT p.*, c.name AS cat_name, d.name AS dept_name, b.name AS branch_name,
                         {sold_sql} AS sold_qty, {last_sql} AS last_sold
                  FROM products p LEFT JOIN categories c ON p.category_id=c.id
                  LEFT JOIN departments d ON c.department_id=d.id LEFT JOIN branches b ON p.branch_id=b.id
                  WHERE p.active=1 {bp} {where}'''
        all_params = [s_from, s_to] + params
        if sold_range:
            sql += (' AND EXISTS (SELECT 1 FROM sale_items si2 JOIN sales s2 ON si2.sale_id=s2.id '
                    'WHERE si2.product_id=p.id AND s2.created_at >= ? AND s2.created_at < DATE_ADD(?, INTERVAL 1 DAY))')
            all_params += [s_from, s_to]
        rows = c.execute(sql + ' ORDER BY p.name', all_params).fetchall()
        low = sorted([p for p in rows if p['stock_qty'] <= p['min_stock']], key=lambda p: p['stock_qty'])
        top = c.execute(f'''SELECT p.name, c.name AS cat_name, SUM(si.quantity) AS total_sold,
                            SUM(si.total_price) AS total_revenue FROM sale_items si
                            JOIN products p ON si.product_id=p.id JOIN sales s ON si.sale_id=s.id
                            LEFT JOIN categories c ON p.category_id=c.id WHERE 1=1 {bs}
                            GROUP BY p.id, p.name, c.name ORDER BY total_sold DESC LIMIT 10''').fetchall()
        everything = c.execute(f'''SELECT p.id, p.name, p.stock_qty, b.name AS branch_name FROM products p
                                   LEFT JOIN branches b ON p.branch_id=b.id
                                   WHERE p.active=1 {bp} ORDER BY p.name''').fetchall()
        has_filter = any(flt[k] for k in ('added_from', 'added_to', 'sold_from', 'sold_to', 'q', 'branch'))
        return render_template('stock.html', low_stock=low, all_stock=rows, top_selling=top,
                               transfer_list=everything, branches=H.branch_list(),
                               add_reasons=list(H.ADD_REASONS), remove_reasons=list(H.REMOVE_REASONS),
                               flt=flt, has_filter=has_filter)

    # ───────────── hook into the app ─────────────
    teams.EP_PERM.update({'analytics_page': 'reports', 'api_analytics': 'reports',
                          'api_analytics_period': 'reports'})
    app.add_url_rule('/analytics', 'analytics_page', analytics_page)
    app.add_url_rule('/api/analytics', 'api_analytics', api_analytics)
    app.add_url_rule('/api/analytics/period', 'api_analytics_period', api_period)
    app.view_functions['stock'] = stock