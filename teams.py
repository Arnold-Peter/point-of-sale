"""Part 2: permissions per role, the roles page, groups and tasks.
Registered from app.py with:  teams.register(app, globals())"""
import os
from datetime import date
import time
from types import SimpleNamespace

from flask import flash, g, jsonify, redirect, render_template, request, session, url_for

T = 'ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci'

# heading -> (key, what it allows, pages it opens, roles that have it at the start)
CATALOG = [
    ('Selling', [
        ('pos', 'POS Terminal: make sales', ('pos', 'checkout', 'api_product'), ('manager', 'cashier')),
        ('sales_history', 'Sales History (cashiers see only their own sales)', ('sales', 'sale_detail'), ('manager', 'cashier')),
        ('customers', 'Customers: view, add and record payments', ('customers', 'add_customer', 'customer_pay'), ('manager', 'cashier')),
    ]),
    ('Inventory', [
        ('products_view', 'View products', ('products',), ('manager', 'cashier')),
        ('products_manage', 'Add, edit and delete products', ('add_product', 'edit_product', 'delete_product'), ('manager',)),
        ('inventory_view', 'View Inventory Levels', ('stock',), ('manager', 'cashier')),
        ('inventory_manage', 'Adjust and transfer stock, Inventory history', ('adjust_stock', 'transfer_stock', 'stock_history'), ('manager',)),
        ('categories', 'Categories and departments', ('categories', 'add_category', 'delete_category', 'departments', 'add_department', 'delete_department'), ('manager',)),
    ]),
    ('Money', [
        ('dashboard', 'Dashboard with profit and loss', ('dashboard', 'api_stats'), ('manager',)),
        ('expenses', 'Expenses', ('expenses', 'add_expense', 'delete_expense'), ('manager',)),
        ('mobile_money', 'Mobile Money', ('mobile_money', 'add_mobile_money', 'delete_mobile_money'), ('manager',)),
        ('reports', 'Reports and PDF export', ('reports', 'report_pdf'), ('manager',)),
    ]),
    ('People', [
        ('staff_view', 'Staff list', ('staff',), ('manager',)),
        ('performance', 'Staff performance', ('staff_performance',), ('manager',)),
        ('logs', 'Logs (sign-in and sign-out times)', ('attendance_report',), ('manager', 'cashier')),
        ('groups_manage', 'Create groups and assign tasks', ('groups_page', 'group_add', 'group_delete', 'group_members', 'task_add', 'task_delete'), ('manager',)),
        ('tasks', 'See and complete my tasks', ('my_tasks', 'task_done'), ('manager', 'cashier')),
    ]),
    ('Branches', [
        ('branches_view', 'Branch list and Branch Overview', ('branches', 'branch_overview', 'api_branch_chart'), ('manager',)),
    ]),
]
OWNER_ONLY = {'users', 'add_user', 'edit_user', 'change_password', 'delete_user', 'toggle_user', 'api_online',
              'requests_page', 'request_decide', 'join_code_new', 'permissions_page', 'permissions_save',
              'roles_page', 'role_change', 'set_salary', 'pay_salary', 'add_branch', 'delete_branch'}
OWNER_ONLY_TEXT = ['Add staff and manage user accounts', 'Approve or decline access requests',
                   'Change roles and permissions', 'Set and pay salaries', 'Add or delete branches']
GRANTABLE = {k for _, items in CATALOG for k, *_ in items}
LABELS = {k: lab for _, items in CATALOG for k, lab, *_ in items}
EP_PERM = {ep: k for _, items in CATALOG for k, _l, eps, _d in items for ep in eps}
DEFAULTS = {r: {k for _, items in CATALOG for k, _l, _e, d in items if r in d} for r in ('manager', 'cashier')}


def migrate():
    from database import get_db
    c = get_db()
    c.execute(f"""CREATE TABLE IF NOT EXISTS role_permissions (
        business_id INT NOT NULL, role VARCHAR(12) NOT NULL, perm VARCHAR(40) NOT NULL,
        PRIMARY KEY (business_id, role, perm)) {T}""")
    c.execute(f"""CREATE TABLE IF NOT EXISTS user_groups (
        id INT AUTO_INCREMENT PRIMARY KEY, business_id INT NOT NULL, name VARCHAR(80) NOT NULL,
        description VARCHAR(255), created_by INT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        UNIQUE KEY uq_group_name (business_id, name)) {T}""")
    c.execute(f"""CREATE TABLE IF NOT EXISTS group_members (
        group_id INT NOT NULL, user_id INT NOT NULL, PRIMARY KEY (group_id, user_id),
        KEY idx_gm_user (user_id)) {T}""")
    c.execute(f"""CREATE TABLE IF NOT EXISTS tasks (
        id INT AUTO_INCREMENT PRIMARY KEY, business_id INT NOT NULL, group_id INT NULL, assigned_to INT NULL,
        title VARCHAR(150) NOT NULL, details VARCHAR(500), due_date DATE NULL, created_by INT NULL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        KEY idx_task_biz (business_id), KEY idx_task_group (group_id), KEY idx_task_user (assigned_to)) {T}""")
    c.execute(f"""CREATE TABLE IF NOT EXISTS task_done (
        task_id INT NOT NULL, user_id INT NOT NULL, done_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (task_id, user_id)) {T}""")
    c.commit()
    c.close()
    print('  Groups, tasks and permissions tables ready')


def register(app, G):
    H = SimpleNamespace(**{k: v for k, v in G.items() if not k.startswith('__')})
    db, _i, deny, audit, clean_text = H.db, H._i, H.deny, H.audit, H.clean_text

    # the new tables are created together with the existing ones when the app starts
    orig_migrations = G['run_migrations']

    def run_all_migrations():
        orig_migrations()
        migrate()
    G['run_migrations'] = run_all_migrations

    # ───────────── permission lookup ─────────────
    def perms_for(role, bid):
        cache = g.setdefault('perm_cache', {})
        if (role, bid) not in cache:
            if role == 'admin':
                cache[(role, bid)] = set(GRANTABLE)
            else:
                rows = db().execute('SELECT perm FROM role_permissions WHERE business_id=? AND role=?',
                                    (bid, role)).fetchall()
                cache[(role, bid)] = ({r['perm'] for r in rows} & GRANTABLE) if rows else set(DEFAULTS.get(role, ()))
        return cache[(role, bid)]

    def perm_gate():
        ep = request.endpoint
        if ep in (None, 'static') or ep in H.PUBLIC or 'user_id' not in session:
            return
        now = time.time()                       # a changed role or branch must take effect quickly
        if now - session.get('role_check', 0) > 30:
            session['role_check'] = now
            row = db().execute('SELECT role, branch_id FROM users WHERE id=?', (session['user_id'],)).fetchone()
            if row and (row['role'] != session.get('role') or row['branch_id'] != session.get('branch_id')):
                session['role'], session['branch_id'] = row['role'], row['branch_id']
                nm = db().execute('SELECT name FROM branches WHERE id=?', (row['branch_id'],)).fetchone()
                session['branch_name'] = nm['name'] if nm else 'All Branches'
        role = session.get('role')
        if ep in OWNER_ONLY:
            ok = role == 'admin'
        elif ep in EP_PERM:
            ok = EP_PERM[ep] in perms_for(role, _i('business_id'))
        else:
            return
        if ok:
            return
        if H.wants_json():
            return jsonify({'success': False, 'message': 'You do not have permission to do that.'}), 403
        flash('You do not have permission to open that. Ask the business owner for access.', 'error')
        mine = perms_for(role, _i('business_id'))
        return redirect(url_for('pos' if ('pos' in mine and ep not in ('pos', 'checkout')) else 'account'))

    # ───────────── permissions page ─────────────
    def permissions_page():
        bid = _i('business_id')
        sets = {r: perms_for(r, bid) for r in ('manager', 'cashier')}
        return render_template('permissions.html', catalog=CATALOG, sets=sets, owner_only=OWNER_ONLY_TEXT)

    def permissions_save():
        c, bid = db(), _i('business_id')
        if request.form.get('action') == 'reset':
            c.execute("DELETE FROM role_permissions WHERE business_id=? AND role IN ('manager','cashier')", (bid,))
            c.commit()
            audit('permissions_reset')
            flash('Permissions went back to the standard settings.', 'success')
            return redirect(url_for('permissions_page'))
        for role in ('manager', 'cashier'):
            chosen = {k for k in request.form.getlist('p_' + role) if k in GRANTABLE}
            c.execute('DELETE FROM role_permissions WHERE business_id=? AND role=?', (bid, role))
            c.execute('INSERT INTO role_permissions (business_id, role, perm) VALUES (?,?,?)', (bid, role, '_custom'))
            for k in chosen:
                c.execute('INSERT INTO role_permissions (business_id, role, perm) VALUES (?,?,?)', (bid, role, k))
        c.commit()
        audit('permissions_saved')
        flash('Permissions saved. They apply straight away.', 'success')
        return redirect(url_for('permissions_page'))

    # ───────────── roles page ─────────────
    def roles_page():
        c, bid = db(), _i('business_id')
        people = c.execute('''SELECT u.id, u.full_name, u.email, u.username, u.role, u.branch_id, u.active,
                              b.name AS branch_name,
                              (SELECT owner_id FROM businesses WHERE id=u.business_id) AS owner_id, u.is_super
                              FROM users u LEFT JOIN branches b ON u.branch_id=b.id
                              WHERE u.business_id=? AND u.approval='approved' ORDER BY u.role, u.full_name''', (bid,)).fetchall()
        counts = {r['role']: r['n'] for r in c.execute(
            "SELECT role, COUNT(*) AS n FROM users WHERE business_id=? AND approval='approved' AND active=1 GROUP BY role", (bid,)).fetchall()}
        pending = c.execute("SELECT COUNT(*) FROM access_requests WHERE business_id=? AND status='pending'", (bid,)).fetchone()[0]
        role_perms = {r: [LABELS[k] for _, items in CATALOG for k, *_ in items if k in perms_for(r, bid)]
                      for r in ('manager', 'cashier')}
        return render_template('roles.html', people=people, branches=H.branch_list(), counts=counts,
                               pending=pending, role_perms=role_perms, owner_only=OWNER_ONLY_TEXT)

    def role_change(uid):
        c = db()
        t = c.execute('''SELECT u.id, u.full_name, u.is_super,
                         (SELECT owner_id FROM businesses WHERE id=u.business_id) AS owner_id
                         FROM users u WHERE u.id=?''', (uid,)).fetchone()
        role, branch = request.form.get('role'), request.form.get('branch_id')
        if t['is_super'] or t['id'] == t['owner_id'] or t['id'] == session['user_id']:
            return deny('The owner account cannot be changed here.', 403)
        if role not in ('manager', 'cashier') or not branch:
            return deny('Choose a role and a branch.')
        c.execute('UPDATE users SET role=?, branch_id=? WHERE id=?', (role, branch, uid))
        c.commit()
        audit('role_changed', f'{t["full_name"]} -> {role}')
        flash(f'{t["full_name"]} is now a {role}. It takes effect within 30 seconds.', 'success')
        return redirect(url_for('roles_page'))

    # ───────────── groups and tasks ─────────────
    def group_scope():
        return '' if session.get('role') == 'admin' else f" AND g.created_by={_i('user_id')}"

    def allowed_people():
        return db().execute(f'''SELECT u.id, u.full_name, u.role FROM users u
                                WHERE u.active=1 AND u.approval='approved' {H.ubf('u')}
                                ORDER BY u.full_name''').fetchall()

    def own_group(gid):
        return db().execute(f'SELECT g.id FROM user_groups g WHERE g.id=? AND g.business_id=? {group_scope()}',
                            (gid, _i('business_id'))).fetchone()

    def groups_page():
        c, bid = db(), _i('business_id')
        sc = group_scope()
        groups = c.execute(f'''SELECT g.id, g.name, g.description FROM user_groups g
                               WHERE g.business_id=? {sc} ORDER BY g.name''', (bid,)).fetchall()
        members = {}
        for m in c.execute(f'''SELECT m.group_id, u.id AS user_id, u.full_name, u.role FROM group_members m
                               JOIN users u ON m.user_id=u.id JOIN user_groups g ON m.group_id=g.id
                               WHERE g.business_id=? {sc} ORDER BY u.full_name''', (bid,)).fetchall():
            members.setdefault(m['group_id'], []).append(m)
        tsc = '' if session.get('role') == 'admin' else f" AND t.created_by={_i('user_id')}"
        tasks = c.execute(f'''SELECT t.id, t.title, t.details, t.due_date, g.name AS group_name, a.full_name AS person_name,
                              (SELECT COUNT(*) FROM task_done d WHERE d.task_id=t.id) AS done_count,
                              CASE WHEN t.group_id IS NOT NULL
                                   THEN (SELECT COUNT(*) FROM group_members m WHERE m.group_id=t.group_id)
                                   ELSE 1 END AS total
                              FROM tasks t LEFT JOIN user_groups g ON t.group_id=g.id
                              LEFT JOIN users a ON t.assigned_to=a.id
                              WHERE t.business_id=? {tsc} ORDER BY t.created_at DESC LIMIT 100''', (bid,)).fetchall()
        return render_template('groups.html', groups=groups, members=members, people=allowed_people(),
                               tasks=tasks, today=H.datetime.now().strftime('%Y-%m-%d'))

    def group_add():
        name = clean_text(request.form.get('name'), 80)
        if len(name) < 2:
            return deny('Enter a group name.')
        try:
            db().execute('INSERT INTO user_groups (business_id, name, description, created_by) VALUES (?,?,?,?)',
                         (_i('business_id'), name, clean_text(request.form.get('description'), 255), session['user_id']))
            db().commit()
        except Exception:
            db().rollback()
            return deny('A group with that name already exists.')
        flash(f'Group "{name}" created. Add people to it with the Members button.', 'success')
        return redirect(url_for('groups_page'))

    def group_delete(gid):
        c = db()
        if not own_group(gid):
            return deny('Group not found.', 404)
        for t in c.execute('SELECT id FROM tasks WHERE group_id=?', (gid,)).fetchall():
            c.execute('DELETE FROM task_done WHERE task_id=?', (t['id'],))
        c.execute('DELETE FROM tasks WHERE group_id=?', (gid,))
        c.execute('DELETE FROM group_members WHERE group_id=?', (gid,))
        c.execute('DELETE FROM user_groups WHERE id=?', (gid,))
        c.commit()
        flash('Group deleted, with its tasks.', 'success')
        return redirect(url_for('groups_page'))

    def group_members(gid):
        c = db()
        if not own_group(gid):
            return deny('Group not found.', 404)
        allowed = {p['id'] for p in allowed_people()}
        chosen = {int(x) for x in request.form.getlist('member_ids') if x.isdigit()} & allowed
        for uid in allowed:
            c.execute('DELETE FROM group_members WHERE group_id=? AND user_id=?', (gid, uid))
        for uid in chosen:
            c.execute('INSERT INTO group_members (group_id, user_id) VALUES (?,?)', (gid, uid))
        c.commit()
        flash(f'Group members saved ({len(chosen)} in the allowed list).', 'success')
        return redirect(url_for('groups_page'))

    def task_add():
        c = db()
        title = clean_text(request.form.get('title'), 150)
        kind, _, ident = request.form.get('assignee', '').partition(':')
        group_id = person_id = None
        if len(title) < 2:
            return deny('Enter a task title.')
        if kind == 'g' and ident.isdigit() and own_group(int(ident)):
            group_id = int(ident)
        elif kind == 'u' and ident.isdigit() and int(ident) in {p['id'] for p in allowed_people()}:
            person_id = int(ident)
        else:
            return deny('Choose a group or a person for this task.')
        due = request.form.get('due_date', '').strip()
        try:
            date.fromisoformat(due)
        except ValueError:
            due = None
        c.execute('''INSERT INTO tasks (business_id, group_id, assigned_to, title, details, due_date, created_by)
                     VALUES (?,?,?,?,?,?,?)''', (_i('business_id'), group_id, person_id, title,
                                                clean_text(request.form.get('details'), 500), due, session['user_id']))
        c.commit()
        flash('Task assigned.', 'success')
        return redirect(url_for('groups_page'))

    def task_delete(tid):
        c = db()
        sc = '' if session.get('role') == 'admin' else f" AND created_by={_i('user_id')}"
        if not c.execute(f'SELECT id FROM tasks WHERE id=? AND business_id=? {sc}', (tid, _i('business_id'))).fetchone():
            return deny('Task not found.', 404)
        c.execute('DELETE FROM task_done WHERE task_id=?', (tid,))
        c.execute('DELETE FROM tasks WHERE id=?', (tid,))
        c.commit()
        flash('Task deleted.', 'success')
        return redirect(url_for('groups_page'))

    def my_tasks():
        uid, bid = session['user_id'], _i('business_id')
        rows = db().execute('''SELECT t.id, t.title, t.details, t.due_date, g.name AS group_name,
                               cb.full_name AS by_name, d.done_at
                               FROM tasks t LEFT JOIN user_groups g ON t.group_id=g.id
                               LEFT JOIN users cb ON t.created_by=cb.id
                               LEFT JOIN task_done d ON d.task_id=t.id AND d.user_id=?
                               WHERE t.business_id=? AND (t.assigned_to=? OR
                                     t.group_id IN (SELECT group_id FROM group_members WHERE user_id=?))
                               ORDER BY (d.done_at IS NOT NULL), t.due_date IS NULL, t.due_date, t.created_at DESC
                               LIMIT 200''', (uid, bid, uid, uid)).fetchall()
        return render_template('tasks.html', todo=[r for r in rows if not r['done_at']],
                               done=[r for r in rows if r['done_at']],
                               today=H.datetime.now().strftime('%Y-%m-%d'))

    def task_done(tid):
        c, uid = db(), session['user_id']
        if not c.execute('''SELECT t.id FROM tasks t WHERE t.id=? AND t.business_id=? AND (t.assigned_to=? OR
                            t.group_id IN (SELECT group_id FROM group_members WHERE user_id=?))''',
                         (tid, _i('business_id'), uid, uid)).fetchone():
            return deny('Task not found.', 404)
        if request.form.get('action') == 'undo':
            c.execute('DELETE FROM task_done WHERE task_id=? AND user_id=?', (tid, uid))
        else:
            c.execute('INSERT IGNORE INTO task_done (task_id, user_id) VALUES (?,?)', (tid, uid))
        c.commit()
        return redirect(url_for('my_tasks'))

    # ───────────── menu helpers ─────────────
    def inject_perms():
        if 'user_id' not in session:
            return {'can': lambda key: False, 'open_tasks': lambda: 0}
        if os.environ.get('NODDY_SKIP_DB'):
            return {'can': lambda key: session.get('role') == 'admin', 'open_tasks': lambda: 0}

        def can(key):
            try:
                return key in perms_for(session.get('role'), _i('business_id'))
            except Exception:
                return session.get('role') == 'admin'

        def open_tasks():
            try:
                if 'open_tasks_n' not in g:
                    uid = session['user_id']
                    g.open_tasks_n = db().execute('''SELECT COUNT(*) FROM tasks t WHERE t.business_id=? AND
                        (t.assigned_to=? OR t.group_id IN (SELECT group_id FROM group_members WHERE user_id=?))
                        AND NOT EXISTS (SELECT 1 FROM task_done d WHERE d.task_id=t.id AND d.user_id=?)''',
                        (_i('business_id'), uid, uid, uid)).fetchone()[0]
                return g.open_tasks_n
            except Exception:
                return 0
        return {'can': can, 'open_tasks': open_tasks}

    # ───────────── hook everything into the app ─────────────
    H.ROLE_RULES.clear()                       # the old fixed rules are replaced by perm_gate above
    H.URL_GUARDS['role_change'] = ('user', 'uid')
    app.before_request(perm_gate)
    app.context_processor(inject_perms)
    for path, ep, fn, methods in [
        ('/permissions', 'permissions_page', permissions_page, ['GET']),
        ('/permissions/save', 'permissions_save', permissions_save, ['POST']),
        ('/roles', 'roles_page', roles_page, ['GET']),
        ('/roles/<int:uid>/change', 'role_change', role_change, ['POST']),
        ('/groups', 'groups_page', groups_page, ['GET']),
        ('/groups/add', 'group_add', group_add, ['POST']),
        ('/groups/<int:gid>/delete', 'group_delete', group_delete, ['POST']),
        ('/groups/<int:gid>/members', 'group_members', group_members, ['POST']),
        ('/tasks/add', 'task_add', task_add, ['POST']),
        ('/tasks/<int:tid>/delete', 'task_delete', task_delete, ['POST']),
        ('/tasks', 'my_tasks', my_tasks, ['GET']),
        ('/tasks/<int:tid>/done', 'task_done', task_done, ['POST']),
    ]:
        app.add_url_rule(path, ep, fn, methods=methods)