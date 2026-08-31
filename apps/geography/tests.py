"""Tests for the geography hierarchy itself (Country -> State -> District
-> Mandal -> Panchayat -> Village): uniqueness scoped to each level's
immediate parent, PROTECT-on-delete up the chain, Village's
resolve-through-the-chain properties, and the for_dropdown() query used
by the shopkeeper signup/edit-profile village picker.

The real pilot seed data (apps.geography.migrations) is already present
in the database before any of these tests run -- it's inserted by a
migration, not a fixture, so it isn't rolled back between tests the way
TestCase-created rows are. Every name used below is a "Test ..." name
chosen specifically to not collide with that real data (India / Tamil
Nadu / Telangana / Rangareddy / Tiruchirappalli / Lalgudi /
Manachanallur / Shamshabad / Akilandapuram / Anaiparaikadu / Bongloor /
Irungalur / Kothapally / Pichandarkovil / Pudukudi / Sathambadi / Therku
Chathiram, as of when these tests were written) -- never reuse, delete,
or rely on rows from that seed data here.
"""
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from apps.geography.models import Country, State, District, Mandal, Panchayat, Village


def _make_village(country='Testland', state='Test State', district='Test District',
                   mandal='Test Mandal', panchayat='Test Panchayat', village='Test Village'):
    country_obj = Country.objects.create(name=country)
    state_obj = State.objects.create(country=country_obj, name=state)
    district_obj = District.objects.create(state=state_obj, name=district)
    mandal_obj = Mandal.objects.create(district=district_obj, name=mandal)
    panchayat_obj = Panchayat.objects.create(mandal=mandal_obj, name=panchayat)
    return Village.objects.create(panchayat=panchayat_obj, name=village)


class UniquenessScopedToParentTests(TestCase):
    """Same name is fine under a different parent; a duplicate under the
    *same* parent is rejected -- at every level of the hierarchy."""

    def test_country_name_is_globally_unique(self):
        Country.objects.create(name='Testland')
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Country.objects.create(name='Testland')

    def test_same_state_name_allowed_under_different_countries(self):
        c1 = Country.objects.create(name='Testland One')
        c2 = Country.objects.create(name='Testland Two')
        State.objects.create(country=c1, name='Central')
        # No IntegrityError -- different parent, same name is fine.
        State.objects.create(country=c2, name='Central')
        self.assertEqual(State.objects.filter(name='Central').count(), 2)

    def test_duplicate_state_name_rejected_within_the_same_country(self):
        country = Country.objects.create(name='Testland')
        State.objects.create(country=country, name='Test State')
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                State.objects.create(country=country, name='Test State')

    def test_duplicate_district_name_rejected_within_the_same_state(self):
        country = Country.objects.create(name='Testland')
        state = State.objects.create(country=country, name='Test State')
        District.objects.create(state=state, name='Test District')
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                District.objects.create(state=state, name='Test District')

    def test_same_district_name_allowed_under_different_states(self):
        country = Country.objects.create(name='Testland')
        s1 = State.objects.create(country=country, name='Test State One')
        s2 = State.objects.create(country=country, name='Test State Two')
        District.objects.create(state=s1, name='Central')
        District.objects.create(state=s2, name='Central')
        self.assertEqual(District.objects.filter(name='Central').count(), 2)

    def test_duplicate_mandal_name_rejected_within_the_same_district(self):
        country = Country.objects.create(name='Testland')
        state = State.objects.create(country=country, name='Test State')
        district = District.objects.create(state=state, name='Test District')
        Mandal.objects.create(district=district, name='Test Mandal')
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Mandal.objects.create(district=district, name='Test Mandal')

    def test_duplicate_panchayat_name_rejected_within_the_same_mandal(self):
        country = Country.objects.create(name='Testland')
        state = State.objects.create(country=country, name='Test State')
        district = District.objects.create(state=state, name='Test District')
        mandal = Mandal.objects.create(district=district, name='Test Mandal')
        Panchayat.objects.create(mandal=mandal, name='Test Panchayat')
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Panchayat.objects.create(mandal=mandal, name='Test Panchayat')

    def test_duplicate_village_name_rejected_within_the_same_panchayat(self):
        country = Country.objects.create(name='Testland')
        state = State.objects.create(country=country, name='Test State')
        district = District.objects.create(state=state, name='Test District')
        mandal = Mandal.objects.create(district=district, name='Test Mandal')
        panchayat = Panchayat.objects.create(mandal=mandal, name='Test Panchayat')
        Village.objects.create(panchayat=panchayat, name='Test Village')
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Village.objects.create(panchayat=panchayat, name='Test Village')

    def test_same_village_name_allowed_under_different_panchayats(self):
        country = Country.objects.create(name='Testland')
        state = State.objects.create(country=country, name='Test State')
        district = District.objects.create(state=state, name='Test District')
        mandal = Mandal.objects.create(district=district, name='Test Mandal')
        p1 = Panchayat.objects.create(mandal=mandal, name='Test Panchayat One')
        p2 = Panchayat.objects.create(mandal=mandal, name='Test Panchayat Two')
        Village.objects.create(panchayat=p1, name='Main Village')
        Village.objects.create(panchayat=p2, name='Main Village')
        self.assertEqual(Village.objects.filter(name='Main Village').count(), 2)


class ProtectOnDeleteTests(TestCase):
    """Deleting a level with children beneath it must be blocked -- a
    shop's resolved address (panchayat/mandal/district/state/country,
    all read live off Village.panchayat) must never end up pointing at
    nothing because an ancestor row vanished."""

    def setUp(self):
        self.village = _make_village()

    def test_cannot_delete_a_country_with_states(self):
        with self.assertRaises(ProtectedError):
            Country.objects.get(name='Testland').delete()

    def test_cannot_delete_a_state_with_districts(self):
        with self.assertRaises(ProtectedError):
            State.objects.get(name='Test State').delete()

    def test_cannot_delete_a_district_with_mandals(self):
        with self.assertRaises(ProtectedError):
            District.objects.get(name='Test District').delete()

    def test_cannot_delete_a_mandal_with_panchayats(self):
        with self.assertRaises(ProtectedError):
            Mandal.objects.get(name='Test Mandal').delete()

    def test_cannot_delete_a_panchayat_with_villages(self):
        with self.assertRaises(ProtectedError):
            Panchayat.objects.get(name='Test Panchayat').delete()

    def test_leaf_village_can_be_deleted(self):
        # No children beneath a Village -- deleting one on its own (no
        # shopkeeper referencing it) is fine.
        self.village.delete()
        self.assertFalse(Village.objects.filter(pk=self.village.pk).exists())


class VillageResolutionTests(TestCase):
    def setUp(self):
        self.village = _make_village(
            country='Testland', state='Test State', district='Test District',
            mandal='Test Mandal', panchayat='Test Panchayat', village='Test Village',
        )

    def test_str_is_just_the_village_name(self):
        # Deliberately not the full chain -- see the model's own comment
        # on why (matches every existing {{ shopkeeper.village }} usage).
        self.assertEqual(str(self.village), 'Test Village')

    def test_resolves_the_whole_chain_through_panchayat(self):
        self.assertEqual(self.village.panchayat.name, 'Test Panchayat')
        self.assertEqual(self.village.mandal.name, 'Test Mandal')
        self.assertEqual(self.village.district.name, 'Test District')
        self.assertEqual(self.village.state.name, 'Test State')
        self.assertEqual(self.village.country.name, 'Testland')

    def test_full_path_is_village_to_state_comma_separated(self):
        self.assertEqual(
            self.village.full_path,
            'Test Village, Test Panchayat, Test Mandal, Test District, Test State',
        )


class ForDropdownTests(TestCase):
    def test_prefetches_the_whole_chain_in_one_query(self):
        village = _make_village()

        # 1 query for the villages themselves (with the whole parent
        # chain joined in via select_related) -- walking .state/.country/
        # etc. on each result afterward must not trigger any further
        # queries, or for_dropdown()'s whole point (no N+1 on the
        # picker page) is defeated. Covers every row (including the real
        # seed data, already in the database) since that's genuinely
        # what the picker renders.
        with self.assertNumQueries(1):
            villages = list(Village.for_dropdown())
            for v in villages:
                v.full_path

        self.assertIn(village, villages)

    def test_ordered_by_state_then_district_then_mandal_then_panchayat_then_name(self):
        # "AAA ..." sorts before every real seed state name (Tamil Nadu,
        # Telangana) and before "Testland"/"Test State" from other tests
        # in this file -- keeps this test's own two villages verifiably
        # adjacent and first, without needing to filter out the (much
        # larger, shared) real seed data from the comparison. Both share
        # the same country/state/district/mandal on purpose, so the only
        # thing that can be sorting them is the panchayat-name tiebreak.
        country = Country.objects.create(name='AAA Testland')
        state = State.objects.create(country=country, name='AAA Test State')
        district = District.objects.create(state=state, name='AAA Test District')
        mandal = Mandal.objects.create(district=district, name='AAA Test Mandal')
        panchayat_one = Panchayat.objects.create(mandal=mandal, name='AAA Test Panchayat One')
        panchayat_two = Panchayat.objects.create(mandal=mandal, name='AAA Test Panchayat Two')
        first = Village.objects.create(panchayat=panchayat_one, name='AAA Village One')
        second = Village.objects.create(panchayat=panchayat_two, name='AAA Village Two')

        ordered = list(Village.for_dropdown())
        self.assertEqual(ordered[0], first)
        self.assertEqual(ordered[1], second)
