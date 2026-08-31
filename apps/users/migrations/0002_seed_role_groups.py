"""Seeds the three role groups. Group membership (plus whether a
Customer/Shopkeeper profile row exists) is how a User's role is expressed
-- see apps.users.models.User's docstring.
"""
from django.db import migrations

ROLE_GROUPS = ['Customers', 'Shop Owners', 'Admins']


def seed_groups(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    for name in ROLE_GROUPS:
        Group.objects.get_or_create(name=name)


def unseed_groups(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Group.objects.filter(name__in=ROLE_GROUPS).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0001_initial'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.RunPython(seed_groups, unseed_groups),
    ]
