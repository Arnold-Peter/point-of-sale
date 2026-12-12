import getpass

from auth import hash_password
from database import get_db
from security import password_problem

username = input('Username or email to reset (press Enter for admin): ').strip().lower() or 'admin'
pw = getpass.getpass('New password: ')
problem = password_problem(pw, username)
if problem:
    raise SystemExit(problem)
if pw != getpass.getpass('Repeat new password: '):
    raise SystemExit('The two passwords do not match.')
c = get_db()
u = c.execute('SELECT id FROM users WHERE LOWER(username)=? OR LOWER(email)=?', (username, username)).fetchone()
if not u:
    raise SystemExit('No such user.')
c.execute('UPDATE users SET password=?, active=1 WHERE id=?', (hash_password(pw), u['id']))
c.execute("UPDATE user_sessions SET logout_at=NOW(), end_reason='logout' WHERE user_id=? AND logout_at IS NULL", (u['id'],))
c.commit()
print('Password changed. You can sign in now.')