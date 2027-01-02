import os
from pathlib import Path

os.environ["INVENTORY_MANAGER_SKIP_DOTENV"] = "true"

from .settings import *  # noqa: F403


DEBUG = False
SECRET_KEY = os.getenv("SECRET_KEY", "inventory-manager-validation-only")
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "testserver"]
SECURE_SSL_REDIRECT = False
SECURE_REDIRECT_EXEMPT = []

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("DB_NAME", "inventory_manager_mt_test"),
        "USER": os.getenv("DB_USER", "postgres"),
        "PASSWORD": os.getenv("DB_PASSWORD", "postgres"),
        "HOST": os.getenv("DB_HOST", "127.0.0.1"),
        "PORT": os.getenv("DB_PORT", "5432"),
        "CONN_MAX_AGE": 0,
        "OPTIONS": {
            "connect_timeout": 10,
        },
    }
}

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "multi-tenant-validation",
    }
}

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
MEDIA_ROOT = Path(os.getenv("TMPDIR", "/tmp")) / "inventory-manager-validation-media"
DISABLE_BARCODE_LABEL_GENERATION = True
TENANT_BIND_LEGACY_SINGLE = True
TENANT_FAIL_CLOSED = False
AZURE_FUNCTION_URL = ""
AZURE_FUNCTION_KEY = ""
AZURE_STORAGE_ACCOUNT_NAME = ""
AZURE_STORAGE_ACCOUNT_KEY = ""
