from django.apps import AppConfig


class ProductsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.products'

    def ready(self):
        # Registers HEIC/HEIF support with Pillow -- process-wide, once,
        # here rather than at import time in whichever module happens to
        # touch PIL.Image first (apps.common.validators, apps.products.
        # views._prepare_product_photo, and Django's own ImageField
        # validation in ProductAdmin all open images independently).
        # AppConfig.ready() is guaranteed to run for every installed app,
        # for all of them, before any view is ever called -- unlike a
        # module-level import, which only takes effect if and when
        # something happens to import that particular module first.
        import pillow_heif
        pillow_heif.register_heif_opener()
