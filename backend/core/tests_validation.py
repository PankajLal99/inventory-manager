import os
from pathlib import Path

from django.test import SimpleTestCase, override_settings


class ValidationConfigurationTests(SimpleTestCase):
    def test_validation_settings_are_isolated_from_runtime_infrastructure(self):
        from backend.config import test_settings

        self.assertFalse(test_settings.DEBUG)
        self.assertFalse(test_settings.SECURE_SSL_REDIRECT)
        self.assertEqual(
            test_settings.DATABASES["default"]["ENGINE"],
            "django.db.backends.postgresql",
        )
        self.assertEqual(
            test_settings.CACHES["default"]["BACKEND"],
            "django.core.cache.backends.locmem.LocMemCache",
        )
        self.assertEqual(
            test_settings.EMAIL_BACKEND,
            "django.core.mail.backends.locmem.EmailBackend",
        )
        self.assertEqual(
            test_settings.PASSWORD_HASHERS,
            ["django.contrib.auth.hashers.MD5PasswordHasher"],
        )

    @override_settings(ROOT_URLCONF="backend.config.urls")
    def test_validation_workflow_has_no_production_side_effects(self):
        repository_root = Path(__file__).resolve().parents[2]
        workflow_path = repository_root / ".github" / "workflows" / "validate.yml"

        contents = workflow_path.read_text()

        self.assertIn("pull_request:", contents)
        self.assertIn("workflow_dispatch:", contents)
        self.assertIn("backend.config.test_settings", contents)
        self.assertNotIn("aws-actions/configure-aws-credentials", contents)
        self.assertNotIn("ssh ", contents)
        self.assertNotIn("secrets.", contents)


class ValidationEnvironmentTests(SimpleTestCase):
    def test_validation_settings_do_not_require_secret_key(self):
        secret_key = os.environ.pop("SECRET_KEY", None)
        try:
            from backend.config import test_settings

            self.assertTrue(test_settings.SECRET_KEY)
        finally:
            if secret_key is not None:
                os.environ["SECRET_KEY"] = secret_key
