from mailer import _deliver, code_email

to = input('Send a test email to: ').strip()
subject, html, text = code_email('verify', 'Test', '123456')
_deliver(to, subject, html, text)
print('Finished. Check the inbox and Spam. Any problem was printed above as EMAIL ERROR.')