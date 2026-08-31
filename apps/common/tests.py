"""Tests for apps.common's own shared helpers (not tied to any one app's
models) -- validate_image_upload and the production-settings deploy
checks. apps.common isn't a registered Django app (no models/migrations
of its own -- see its own package docstring), but `manage.py test
apps.common` still discovers and runs this file directly by import path.
"""
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from PIL import Image

from apps.common.deploy_checks import (
    check_secret_key, check_allowed_hosts, check_csrf_trusted_origins,
    check_database_credentials, check_email_credentials,
)
from apps.common.validators import validate_image_upload, MAX_UPLOAD_IMAGE_MB


def _fake_image(fmt='JPEG', size=(10, 10), ext=None):
    buffer = BytesIO()
    Image.new('RGB', size, (255, 0, 0)).save(buffer, format=fmt)
    buffer.seek(0)
    ext = ext or fmt.lower()
    return SimpleUploadedFile(f'photo.{ext}', buffer.read(), content_type=f'image/{ext}')


class ValidateImageUploadTests(SimpleTestCase):
    def test_no_file_is_valid(self):
        # Every image upload this guards is optional.
        self.assertIsNone(validate_image_upload(None))

    def test_real_jpeg_is_valid(self):
        self.assertIsNone(validate_image_upload(_fake_image('JPEG')))

    def test_real_png_is_valid(self):
        self.assertIsNone(validate_image_upload(_fake_image('PNG')))

    def test_real_heic_is_valid(self):
        # An iPhone's camera saves to HEIC by default (since iOS 11) --
        # without pillow-heif registered, Image.open() can't decode this
        # at all, and every camera-captured photo (as opposed to one
        # picked from the gallery, often already JPEG) would be rejected
        # as "doesn't look like a valid image".
        self.assertIsNone(validate_image_upload(_fake_image('HEIF', ext='heic')))

    def test_non_image_file_is_rejected(self):
        fake = SimpleUploadedFile('malware.jpg', b'not actually an image', content_type='image/jpeg')
        error = validate_image_upload(fake)
        self.assertIsNotNone(error)

    def test_disguised_html_is_rejected_despite_image_extension_and_content_type(self):
        # Neither the filename nor the browser-supplied Content-Type can
        # be trusted -- this is the whole point of actually decoding the
        # file with Pillow rather than checking either of those.
        payload = SimpleUploadedFile(
            'photo.jpg', b'<script>alert(1)</script>', content_type='image/jpeg',
        )
        self.assertIsNotNone(validate_image_upload(payload))

    def test_oversized_image_is_rejected(self):
        fake = _fake_image('JPEG')
        fake.size = (MAX_UPLOAD_IMAGE_MB * 1024 * 1024) + 1
        error = validate_image_upload(fake)
        self.assertIsNotNone(error)
        self.assertIn(str(MAX_UPLOAD_IMAGE_MB), error)

    def test_image_at_exactly_the_limit_is_accepted(self):
        fake = _fake_image('JPEG')
        fake.size = MAX_UPLOAD_IMAGE_MB * 1024 * 1024
        self.assertIsNone(validate_image_upload(fake))

    def test_unsupported_format_is_rejected(self):
        # BMP decodes fine in Pillow but isn't in the allowed web-safe set.
        self.assertIsNotNone(validate_image_upload(_fake_image('BMP')))

    def test_custom_max_mb_is_respected(self):
        fake = _fake_image('JPEG')
        fake.size = 2 * 1024 * 1024
        self.assertIsNotNone(validate_image_upload(fake, max_mb=1))
        self.assertIsNone(validate_image_upload(fake, max_mb=3))


# ---------------------------------------------------------------------------
# Deployment configuration -- the pure validation logic behind
# config/settings/production.py's startup guard rails (see that module
# and apps.common.deploy_checks's own docstring for why the logic lives
# here, testable with synthetic inputs, rather than only inline in a
# settings module).
# ---------------------------------------------------------------------------
class DeployChecksTests(SimpleTestCase):
    def test_missing_secret_key_rejected(self):
        self.assertIsNotNone(check_secret_key(None))
        self.assertIsNotNone(check_secret_key(''))

    def test_placeholder_secret_key_rejected(self):
        # The exact .env.example placeholder -- confirms this wouldn't
        # slip through just for "looking like" a real value.
        self.assertIsNotNone(check_secret_key('replace-with-a-long-random-secret-key'))

    def test_short_secret_key_rejected(self):
        self.assertIsNotNone(check_secret_key('x' * 49))

    def test_real_length_secret_key_accepted(self):
        self.assertIsNone(check_secret_key('x' * 50))
        self.assertIsNone(check_secret_key('a-genuinely-random-64-character-secret-value-1234567890abcd'))

    def test_dev_default_allowed_hosts_rejected(self):
        self.assertIsNotNone(check_allowed_hosts(['127.0.0.1', 'localhost']))
        self.assertIsNotNone(check_allowed_hosts(['localhost']))
        self.assertIsNotNone(check_allowed_hosts(['127.0.0.1']))

    def test_empty_allowed_hosts_rejected(self):
        self.assertIsNotNone(check_allowed_hosts([]))

    def test_real_hostname_accepted(self):
        self.assertIsNone(check_allowed_hosts(['example.com']))
        # A real hostname alongside the dev defaults is still fine -- the
        # check only rejects when *nothing but* the dev defaults is set.
        self.assertIsNone(check_allowed_hosts(['example.com', '127.0.0.1']))

    def test_empty_csrf_trusted_origins_rejected(self):
        self.assertIsNotNone(check_csrf_trusted_origins([]))

    def test_real_csrf_trusted_origin_accepted(self):
        self.assertIsNone(check_csrf_trusted_origins(['https://example.com']))

    def test_missing_database_credentials_rejected(self):
        self.assertIsNotNone(check_database_credentials(None, None))
        self.assertIsNotNone(check_database_credentials('produser', None))
        self.assertIsNotNone(check_database_credentials(None, 'prodpass'))
        self.assertIsNotNone(check_database_credentials('', ''))

    def test_real_database_credentials_accepted(self):
        self.assertIsNone(check_database_credentials('produser', 'prodpass'))

    def test_missing_email_credentials_rejected(self):
        self.assertIsNotNone(check_email_credentials(None, None))
        self.assertIsNotNone(check_email_credentials('user@example.com', None))
        self.assertIsNotNone(check_email_credentials(None, 'apppassword'))

    def test_real_email_credentials_accepted(self):
        self.assertIsNone(check_email_credentials('user@example.com', 'apppassword'))
