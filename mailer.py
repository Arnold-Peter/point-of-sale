import base64
import json
import smtplib
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage
from email.utils import formataddr
from html import escape

import config

_tok = {'value': '', 'exp': 0}
_tok_lock = threading.Lock()


def _gmail_token():
    with _tok_lock:
        now = time.time()
        if _tok['value'] and now < _tok['exp'] - 60:
            return _tok['value']
        data = urllib.parse.urlencode({
            'client_id': config.GMAIL_CLIENT_ID, 'client_secret': config.GMAIL_CLIENT_SECRET,
            'refresh_token': config.GMAIL_REFRESH_TOKEN, 'grant_type': 'refresh_token'}).encode()
        res = json.loads(urllib.request.urlopen(
            urllib.request.Request('https://oauth2.googleapis.com/token', data=data),
            timeout=15).read())
        _tok['value'] = res['access_token']
        _tok['exp'] = now + int(res.get('expires_in', 3600))
        return _tok['value']


def _build(to, subject, html, text, sender):
    msg = EmailMessage()
    msg['To'], msg['Subject'] = to, subject
    msg['From'] = formataddr((config.MAIL_FROM_NAME, sender))
    msg.set_content(text or 'Please open this email in an HTML viewer.')
    msg.add_alternative(html, subtype='html')
    return msg


def _deliver(to, subject, html, text):
    try:
        if config.GMAIL_CLIENT_ID and config.GMAIL_CLIENT_SECRET \
                and config.GMAIL_REFRESH_TOKEN and config.GMAIL_SENDER:
            raw = base64.urlsafe_b64encode(
                _build(to, subject, html, text, config.GMAIL_SENDER).as_bytes()).decode()
            req = urllib.request.Request(
                'https://gmail.googleapis.com/gmail/v1/users/me/messages/send',
                data=json.dumps({'raw': raw}).encode(),
                headers={'Authorization': 'Bearer ' + _gmail_token(),
                         'Content-Type': 'application/json'}, method='POST')
            urllib.request.urlopen(req, timeout=15).read()
        elif config.BREVO_API_KEY and config.MAIL_FROM:
            req = urllib.request.Request(
                'https://api.brevo.com/v3/smtp/email',
                data=json.dumps({'sender': {'name': config.MAIL_FROM_NAME, 'email': config.MAIL_FROM},
                                 'to': [{'email': to}], 'subject': subject,
                                 'htmlContent': html}).encode(),
                headers={'api-key': config.BREVO_API_KEY,
                         'content-type': 'application/json', 'accept': 'application/json'},
                method='POST')
            urllib.request.urlopen(req, timeout=15).read()
        elif config.SMTP_HOST and config.MAIL_FROM:
            with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=15) as s:
                s.starttls()
                if config.SMTP_USER:
                    s.login(config.SMTP_USER, config.SMTP_PASSWORD)
                s.send_message(_build(to, subject, html, text, config.MAIL_FROM))
        else:
            print(f'\n[EMAIL NOT CONFIGURED] To: {to}\n{subject}\n{text}\n', flush=True)
    except urllib.error.HTTPError as e:
        body = e.read()[:400]
        if b'invalid_grant' in body:
            print('EMAIL ERROR: the Gmail refresh token expired or was revoked. '
                  'Create a new one and update GMAIL_REFRESH_TOKEN.', flush=True)
        else:
            print('EMAIL ERROR', e.code, body, flush=True)
        if e.code == 401:
            _tok['exp'] = 0
    except Exception as e:
        print('EMAIL ERROR', repr(e), flush=True)


def send_email(to, subject, html, text=''):
    """Sent in the background so the page responds immediately."""
    threading.Thread(target=_deliver, args=(to, subject, html, text), daemon=True).start()


def code_email(purpose, name, code):
    title = 'Verify your email' if purpose == 'verify' else 'Reset your password'
    intro = ('Welcome to Noddy Store POS! Use this code to verify your email address.'
             if purpose == 'verify'
             else 'We received a request to reset your password. Use this code to continue.')
    html = (f'<div style="font-family:Segoe UI,Arial,sans-serif;max-width:480px;margin:auto;padding:24px">'
            f'<h2 style="margin:0 0 12px">{title}</h2><p>Hello {escape(name)},</p><p>{intro}</p>'
            f'<p style="font-size:32px;letter-spacing:8px;font-weight:700;background:#f1f5f9;'
            f'padding:14px;text-align:center;border-radius:8px">{code}</p>'
            f'<p>This code expires in 15 minutes. If you did not ask for it, ignore this email. '
            f'Your account is safe.</p><p style="color:#64748b;font-size:12px">Noddy Store POS</p></div>')
    text = f'{title}\nYour code: {code}\nIt expires in 15 minutes.'
    return f'{title} - Noddy Store POS', html, text