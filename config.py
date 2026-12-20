import os
from dotenv import load_dotenv

load_dotenv()

# Database Configuration

MYSQL_HOST = os.getenv("MYSQL_HOST")
MYSQL_PORT = int(os.getenv("MYSQL_PORT", 3306))
MYSQL_USER = os.getenv("MYSQL_USER")
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD")
MYSQL_DATABASE = os.getenv("MYSQL_DATABASE")
TIMEZONE_OFFSET = '+03:00'     # Tanzania (East Africa Time)


SECRET_KEY = os.environ.get('SECRET_KEY', '')
IS_PRODUCTION = bool(os.environ.get('RENDER'))

GMAIL_CLIENT_ID = os.environ.get('GMAIL_CLIENT_ID', '')
GMAIL_CLIENT_SECRET = os.environ.get('GMAIL_CLIENT_SECRET', '')
GMAIL_REFRESH_TOKEN = os.environ.get('GMAIL_REFRESH_TOKEN', '')
GMAIL_SENDER = os.environ.get('GMAIL_SENDER', '')

MAIL_FROM_NAME = os.environ.get('MAIL_FROM_NAME', 'Noddy Store POS')
MAIL_FROM = os.environ.get('MAIL_FROM', '')
BREVO_API_KEY = os.environ.get('BREVO_API_KEY', '')
SMTP_HOST = os.environ.get('SMTP_HOST', '')
SMTP_PORT = int(os.environ.get('SMTP_PORT', '587'))
SMTP_USER = os.environ.get('SMTP_USER', '')
SMTP_PASSWORD = os.environ.get('SMTP_PASSWORD', '')