"""Adds accounts (businesses), email codes and an audit log to the existing database."""
from database import get_db

T = 'ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci'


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
    c.execute(f"""CREATE TABLE IF NOT EXISTS rate_hits (
        id BIGINT AUTO_INCREMENT PRIMARY KEY,
        bucket VARCHAR(190) NOT NULL,
        hit_at DOUBLE NOT NULL,
        KEY idx_rate_bucket (bucket, hit_at)) {T}""")

    _add_col(c, 'branches', 'business_id', 'INT NULL')
    _add_col(c, 'users', 'business_id', 'INT NULL')
    _add_col(c, 'users', 'email', 'VARCHAR(190) NULL')
    _add_col(c, 'users', 'phone', 'VARCHAR(40) NULL')
    _add_col(c, 'users', 'email_verified', 'TINYINT(1) NOT NULL DEFAULT 1')
    _add_col(c, 'users', 'is_super', 'TINYINT(1) NOT NULL DEFAULT 0')
    _add_idx(c, 'branches', 'idx_branches_business', 'business_id')
    _add_idx(c, 'users', 'idx_users_business', 'business_id')
    _add_idx(c, 'users', 'uq_users_email', 'email', unique=True)
    _add_col(c, 'sales', 'voided_at', 'DATETIME NULL')
    _add_col(c, 'sales', 'voided_by', 'INT NULL')
    _add_col(c, 'sales', 'void_reason', 'VARCHAR(255) NULL')
    # Freeze today's buying price onto old lines once, when the cost column first appears.
    stamp_cost = not _col(c, 'sale_items', 'unit_cost')
    _add_col(c, 'sale_items', 'unit_cost', 'DECIMAL(15,2) NULL')
    if stamp_cost:
        c.execute('''UPDATE sale_items si JOIN products p ON p.id=si.product_id
                     SET si.unit_cost=p.buying_price WHERE si.unit_cost IS NULL''')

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
    c.commit()
    c.close()
    print('  Accounts migration ready')