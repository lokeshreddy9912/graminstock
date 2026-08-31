"""Pilot geography seed data.

Tamil Nadu -> Tiruchirappalli -> Lalgudi/Manachanallur -> ... -> the 7
villages below, plus a small, unrelated Telangana branch (proving the
hierarchy isn't hardcoded to one state/district, and exercising the "same
name allowed under a different parent" half of the uniqueness constraints
-- each level's UniqueConstraint is scoped to its immediate parent, not
global).

Real deployments should expand this through Django admin (all six levels
are registered there) rather than by hand-editing this migration.
"""
from django.db import migrations


# panchayat -> [villages]. This pilot follows the common convention of
# naming each panchayat after its main village.
LALGUDI_PANCHAYATS = {
    'Therku Chathiram': ['Therku Chathiram'],
    'Pudukudi': ['Pudukudi'],
    'Sathambadi': ['Sathambadi'],
    'Akilandapuram': ['Akilandapuram'],
}
MANACHANALLUR_PANCHAYATS = {
    'Irungalur': ['Irungalur'],
    'Pichandarkovil': ['Pichandarkovil'],
    'Anaiparaikadu': ['Anaiparaikadu'],
}

TELANGANA_PANCHAYATS = {
    'Bongloor': ['Bongloor', 'Kothapally'],
}


def seed_pilot_geography(apps, schema_editor):
    Country = apps.get_model('geography', 'Country')
    State = apps.get_model('geography', 'State')
    District = apps.get_model('geography', 'District')
    Mandal = apps.get_model('geography', 'Mandal')
    Panchayat = apps.get_model('geography', 'Panchayat')
    Village = apps.get_model('geography', 'Village')

    india = Country.objects.create(name='India')

    tamil_nadu = State.objects.create(country=india, name='Tamil Nadu')
    tiruchirappalli = District.objects.create(state=tamil_nadu, name='Tiruchirappalli')

    lalgudi = Mandal.objects.create(district=tiruchirappalli, name='Lalgudi')
    for panchayat_name, villages in LALGUDI_PANCHAYATS.items():
        panchayat = Panchayat.objects.create(mandal=lalgudi, name=panchayat_name)
        for village_name in villages:
            Village.objects.create(panchayat=panchayat, name=village_name)

    manachanallur = Mandal.objects.create(district=tiruchirappalli, name='Manachanallur')
    for panchayat_name, villages in MANACHANALLUR_PANCHAYATS.items():
        panchayat = Panchayat.objects.create(mandal=manachanallur, name=panchayat_name)
        for village_name in villages:
            Village.objects.create(panchayat=panchayat, name=village_name)

    telangana = State.objects.create(country=india, name='Telangana')
    rangareddy = District.objects.create(state=telangana, name='Rangareddy')
    shamshabad = Mandal.objects.create(district=rangareddy, name='Shamshabad')
    for panchayat_name, villages in TELANGANA_PANCHAYATS.items():
        panchayat = Panchayat.objects.create(mandal=shamshabad, name=panchayat_name)
        for village_name in villages:
            Village.objects.create(panchayat=panchayat, name=village_name)


def unseed_pilot_geography(apps, schema_editor):
    Country = apps.get_model('geography', 'Country')
    State = apps.get_model('geography', 'State')
    District = apps.get_model('geography', 'District')
    Mandal = apps.get_model('geography', 'Mandal')
    Panchayat = apps.get_model('geography', 'Panchayat')
    Village = apps.get_model('geography', 'Village')

    india = Country.objects.filter(name='India').first()
    if not india:
        return
    # Every level uses on_delete=PROTECT, so this has to walk down and
    # delete leaf-first -- Country.delete() alone would raise ProtectedError.
    Village.objects.filter(panchayat__mandal__district__state__country=india).delete()
    Panchayat.objects.filter(mandal__district__state__country=india).delete()
    Mandal.objects.filter(district__state__country=india).delete()
    District.objects.filter(state__country=india).delete()
    State.objects.filter(country=india).delete()
    india.delete()


class Migration(migrations.Migration):

    dependencies = [
        ('geography', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(seed_pilot_geography, unseed_pilot_geography),
    ]
