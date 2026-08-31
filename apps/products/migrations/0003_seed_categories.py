"""Seeds the 5 pilot product categories -- what used to be the fixed
Product.CATEGORY_CHOICES list, now real ProductCategory rows (see
apps.products.models.ProductCategory). Translations mirror the strings
already in apps/locale.
"""
from django.db import migrations

# key -> (english, hindi, tamil, telugu)
CATEGORIES = [
    ('groceries', 'Groceries', 'किराना', 'மளிகைப் பொருட்கள்', 'కిరాణా సరుకులు'),
    ('tools', 'Tools', 'औज़ार', 'கருவிகள்', 'పనిముట్లు'),
    ('pumps_pipes', 'Pumps & Pipes', 'पंप और पाइप', 'பம்புகள் & குழாய்கள்', 'పంపులు & పైపులు'),
    ('plants_seeds', 'Plants & Seeds', 'पौधे और बीज', 'செடிகள் & விதைகள்', 'మొక్కలు & విత్తనాలు'),
    ('medicine', 'Medicine', 'दवा', 'மருந்து', 'మందు'),
]


def seed_categories(apps, schema_editor):
    ProductCategory = apps.get_model('products', 'ProductCategory')
    for key, name, name_hi, name_ta, name_te in CATEGORIES:
        ProductCategory.objects.get_or_create(
            key=key, defaults=dict(name=name, name_hi=name_hi, name_ta=name_ta, name_te=name_te),
        )


def unseed_categories(apps, schema_editor):
    ProductCategory = apps.get_model('products', 'ProductCategory')
    ProductCategory.objects.filter(key__in=[c[0] for c in CATEGORIES]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('products', '0002_initial'),
    ]

    operations = [
        migrations.RunPython(seed_categories, unseed_categories),
    ]
