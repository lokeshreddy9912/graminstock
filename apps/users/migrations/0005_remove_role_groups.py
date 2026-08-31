"""Removes the three role groups seeded by 0002_seed_role_groups. Group
membership was never actually read anywhere for authorization -- every
real access-control check in the app is either Django session +
Customer/Shopkeeper profile-row existence (customer side) or a separate
custom shopkeeper session (shop-owner side); see apps.users.models.User's
docstring. Leaving unused, misleadingly-named Groups around ("Customers"
/ "Shop Owners" / "Admins", suggesting they gate something) is worse than
not having them -- see apps.common.roles, deleted alongside this.
"""
from django.db import migrations

ROLE_GROUPS = ['Customers', 'Shop Owners', 'Admins']


def remove_groups(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Group.objects.filter(name__in=ROLE_GROUPS).delete()


def reseed_groups(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    for name in ROLE_GROUPS:
        Group.objects.get_or_create(name=name)


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0004_alter_user_email_user_unique_user_email_ci'),
    ]

    operations = [
        migrations.RunPython(remove_groups, reseed_groups),
    ]
