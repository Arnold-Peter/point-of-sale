"""Adds accounts, email codes, audit log, Inventory history and access requests to the database."""
import secrets

from database import get_db

T = 'ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci'
ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'


def _col(conn, table, col):
    return conn.execute(
        'SELECT COUNT(*) FROM information_schema.columns '
        'WHERE table_schema=DATABASE() AND table_name=? AND column_name=?',
        (table, col)).fetchone()[0] > 0


def _idx(conn, table, name):
    return conn.execute(
        'SELECT COUNT(*) FROM information_schema.statistics '
        'WHERE table_schema=DATABASE() AND table_name=? AND index_name=?',
        (table, name)).fetchone()[0] > 0


def _add_col(conn, table, col, ddl):
    if not _col(conn, table, col):
        conn.execute(f'ALTER TABLE `{table}` ADD COLUMN `{col}` {ddl}')


def _add_idx(conn, table, name, cols, unique=False):
    if not _idx(conn, table, name):
        conn.execute(f'ALTER TABLE `{table}` ADD {"UNIQUE " if unique else ""}INDEX `{name}` ({cols})')


def run_migrations():
    c = get_db()
    c.execute(f"""CREATE TABLE IF NOT EXISTS businesses (
        id INT AUTO_INCREMENT PRIMARY KEY,
        name VARCHAR(120) NOT NULL,
        phone VARCHAR(40), email VARCHAR(190),
        owner_id INT NULL,
        status VARCHAR(12) NOT NULL DEFAULT 'pending',
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        KEY idx_biz_status (status)) {T}""")
    c.execute(f"""CREATE TABLE IF NOT EXISTS auth_codes (
        id INT AUTO_INCREMENT PRIMARY KEY,
        email VARCHAR(190) NOT NULL,
        purpose VARCHAR(10) NOT NULL,
        code_hash CHAR(64) NOT NULL,
        expires_at DATETIME NOT NULL,
        attempts INT NOT NULL DEFAULT 0,
        used TINYINT(1) NOT NULL DEFAULT 0,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        KEY idx_codes (email, purpose, used)) {T}""")
    c.execute(f"""CREATE TABLE IF NOT EXISTS audit_log (
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id INT NULL, business_id INT NULL,
        action VARCHAR(40) NOT NULL, detail VARCHAR(255), ip VARCHAR(64),
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        KEY idx_audit_created (created_at)) {T}""")
    c.execute(f"""CREATE TABLE IF NOT EXISTS stock_movements (
        id INT AUTO_INCREMENT PRIMARY KEY,
        product_id INT NOT NULL,
        branch_id INT NULL,
        user_id INT NULL,
        movement_type VARCHAR(16) NOT NULL,
        qty_change INT NOT NULL,
        qty_after INT NOT NULL,
        reason VARCHAR(40) NULL,
        note VARCHAR(255) NULL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        KEY idx_mov_product (product_id, created_at),
        KEY idx_mov_branch (branch_id, created_at)) {T}""")
    c.execute(f"""CREATE TABLE IF NOT EXISTS access_requests (
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id INT NOT NULL,
        business_id INT NOT NULL,
        status VARCHAR(10) NOT NULL DEFAULT 'pending',
        role_assigned VARCHAR(12) NULL,
        branch_assigned INT NULL,
        note VARCHAR(255) NULL,
        decided_by INT NULL,
        decided_at DATETIME NULL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        KEY idx_req_biz (business_id, status),
        KEY idx_req_user (user_id)) {T}""")

    _add_col(c, 'branches', 'business_id', 'INT NULL')
    _add_col(c, 'users', 'business_id', 'INT NULL')
    _add_col(c, 'users', 'email', 'VARCHAR(190) NULL')
    _add_col(c, 'users', 'phone', 'VARCHAR(40) NULL')
    _add_col(c, 'users', 'email_verified', 'TINYINT(1) NOT NULL DEFAULT 1')
    _add_col(c, 'users', 'is_super', 'TINYINT(1) NOT NULL DEFAULT 0')
    _add_col(c, 'users', 'approval', "VARCHAR(10) NOT NULL DEFAULT 'approved'")
    _add_col(c, 'businesses', 'join_code', 'VARCHAR(12) NULL')
    _add_idx(c, 'branches', 'idx_branches_business', 'business_id')
    _add_idx(c, 'users', 'idx_users_business', 'business_id')
    _add_idx(c, 'users', 'uq_users_email', 'email', unique=True)
    _add_idx(c, 'businesses', 'uq_biz_join_code', 'join_code', unique=True)

    # Your existing shop becomes business #1 and your admin becomes the super admin
    if c.execute('SELECT COUNT(*) FROM businesses').fetchone()[0] == 0:
        owner = c.execute("SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1").fetchone()
        c.execute("INSERT INTO businesses (name, status, owner_id) VALUES ('Noddy Store', 'active', ?)",
                  (owner['id'] if owner else None,))
    bid = c.execute('SELECT MIN(id) FROM businesses').fetchone()[0]
    c.execute('UPDATE branches SET business_id=? WHERE business_id IS NULL', (bid,))
    c.execute('UPDATE users SET business_id=? WHERE business_id IS NULL', (bid,))
    if c.execute('SELECT COUNT(*) FROM users WHERE is_super=1').fetchone()[0] == 0:
        first = c.execute("SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1").fetchone()
        if first:
            c.execute('UPDATE users SET is_super=1 WHERE id=?', (first['id'],))

    # Every business gets a join code that staff use when they sign up
    for b in c.execute('SELECT id FROM businesses WHERE join_code IS NULL').fetchall():
        while True:
            code = ''.join(secrets.choice(ALPHABET) for _ in range(8))
            if not c.execute('SELECT 1 FROM businesses WHERE join_code=?', (code,)).fetchone():
                break
        c.execute('UPDATE businesses SET join_code=? WHERE id=?', (code, b['id']))

    # Products that already hold stock get an "Opening stock" entry so history starts complete
    c.execute("""INSERT INTO stock_movements (product_id, branch_id, movement_type, qty_change, qty_after, reason, note)
                 SELECT id, branch_id, 'opening', stock_qty, stock_qty, 'Opening stock', 'Existing stock when history began'
                 FROM products WHERE active=1 AND stock_qty<>0
                 AND id NOT IN (SELECT product_id FROM stock_movements)""")
    c.commit()
    c.close()
    print('  Accounts, stock-history and access-request migration ready')