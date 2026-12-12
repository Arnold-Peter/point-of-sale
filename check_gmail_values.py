import config


def check(name, value, tests):
    if not value:
        print(f'{name}: MISSING')
        return
    problems = [msg for ok, msg in tests(value) if not ok]
    print(f'{name}: length {len(value)} -> ' + ('looks right' if not problems else 'PROBLEM: ' + '; '.join(problems)))


check('GMAIL_CLIENT_ID', config.GMAIL_CLIENT_ID, lambda v: [
    (v == v.strip(), 'has a space at the start or end'),
    ('"' not in v and "'" not in v, 'contains quote marks'),
    (v.endswith('.apps.googleusercontent.com'), 'must end with .apps.googleusercontent.com'),
    ('paste' not in v.lower(), 'still contains the placeholder text')])
check('GMAIL_CLIENT_SECRET', config.GMAIL_CLIENT_SECRET, lambda v: [
    (v == v.strip(), 'has a space at the start or end'),
    (v.startswith('GOCSPX-'), 'should start with GOCSPX-'),
    ('paste' not in v.lower(), 'still contains the placeholder text')])
check('GMAIL_REFRESH_TOKEN', config.GMAIL_REFRESH_TOKEN, lambda v: [
    (v == v.strip(), 'has a space at the start or end'),
    (v.startswith('1//'), 'should start with 1//'),
    ('paste' not in v.lower(), 'still contains the placeholder text')])
check('GMAIL_SENDER', config.GMAIL_SENDER, lambda v: [
    ('@' in v and ' ' not in v, 'must be one email address')])