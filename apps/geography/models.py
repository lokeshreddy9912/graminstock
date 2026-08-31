"""The approved administrative hierarchy:

    Country -> State -> District -> Mandal -> Panchayat -> Village -> Shop

Each level is its own model with a foreign key to its immediate parent
(never straight to Country) and a uniqueness constraint scoped to that
parent, so e.g. two states can both have a district named "Central" but
the same state can't have two. Shopkeeper (apps.shops.models) only holds a
Village foreign key -- everything above that (panchayat, mandal, district,
state, country) is resolved by walking back up this chain, so the same
consistently-spelled place always resolves to the exact same row instead
of however each shopkeeper happened to type it.
"""
from django.db import models


class Country(models.Model):
    name = models.CharField(max_length=100, unique=True)

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'Countries'

    def __str__(self):
        return self.name


class State(models.Model):
    country = models.ForeignKey(Country, related_name='states', on_delete=models.PROTECT)
    name = models.CharField(max_length=100)

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(fields=['country', 'name'], name='unique_state_per_country'),
        ]

    def __str__(self):
        return self.name


class District(models.Model):
    state = models.ForeignKey(State, related_name='districts', on_delete=models.PROTECT)
    name = models.CharField(max_length=100)

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(fields=['state', 'name'], name='unique_district_per_state'),
        ]
        verbose_name_plural = 'Districts'

    def __str__(self):
        return self.name


class Mandal(models.Model):
    district = models.ForeignKey(District, related_name='mandals', on_delete=models.PROTECT)
    name = models.CharField(max_length=100)

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(fields=['district', 'name'], name='unique_mandal_per_district'),
        ]

    def __str__(self):
        return self.name


class Panchayat(models.Model):
    mandal = models.ForeignKey(Mandal, related_name='panchayats', on_delete=models.PROTECT)
    name = models.CharField(max_length=100)

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(fields=['mandal', 'name'], name='unique_panchayat_per_mandal'),
        ]

    def __str__(self):
        return self.name


class Village(models.Model):
    panchayat = models.ForeignKey(Panchayat, related_name='villages', on_delete=models.PROTECT)
    name = models.CharField(max_length=100)
    # Optional -- only set where a real, verified coordinate is known (see
    # the 0003 migration). Used to auto-suggest the nearest seeded village
    # from a shopkeeper's detected GPS location (apps.geography.views);
    # left null rather than guessed, so a village with no known coordinate
    # simply never comes up as a nearest match instead of risking a wrong
    # one under its name.
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(fields=['panchayat', 'name'], name='unique_village_per_panchayat'),
            models.CheckConstraint(
                condition=models.Q(latitude__isnull=True) | models.Q(latitude__gte=-90, latitude__lte=90),
                name='village_latitude_in_range',
            ),
            models.CheckConstraint(
                condition=models.Q(longitude__isnull=True) | models.Q(longitude__gte=-180, longitude__lte=180),
                name='village_longitude_in_range',
            ),
            models.CheckConstraint(
                # A lone coordinate is meaningless -- either both are set or neither is.
                condition=(
                    models.Q(latitude__isnull=True, longitude__isnull=True) |
                    models.Q(latitude__isnull=False, longitude__isnull=False)
                ),
                name='village_lat_lng_together',
            ),
        ]

    def __str__(self):
        # Deliberately just the plain name (not the full "X, Y, Z" chain) --
        # this is what ends up in {{ shopkeeper.village }} on every page
        # that renders a shop's address, matching how the old plain-text
        # village field used to display.
        return self.name

    # --- Resolve the rest of the hierarchy from a Village, per the
    # required-changes spec ("Resolve panchayat, mandal, district, state,
    # and country through the Village relationship"). `panchayat` is
    # already a real field; these walk the rest of the way up. ---
    @property
    def mandal(self):
        return self.panchayat.mandal

    @property
    def district(self):
        return self.panchayat.mandal.district

    @property
    def state(self):
        return self.panchayat.mandal.district.state

    @property
    def country(self):
        return self.panchayat.mandal.district.state.country

    @property
    def full_path(self):
        """'Village, Panchayat, Mandal, District, State' -- used where the
        full chain needs to be shown in one string (e.g. the village picker
        on the shopkeeper signup/edit-profile forms), since plain __str__
        deliberately stays just the village name."""
        return ', '.join([
            self.name, self.panchayat.name, self.mandal.name,
            self.district.name, self.state.name,
        ])

    @classmethod
    def for_dropdown(cls):
        """All villages, with the whole parent chain pre-fetched in one
        query, ordered so same-state/district/mandal/panchayat villages sit
        together -- what the signup/edit-profile village picker renders."""
        return cls.objects.select_related(
            'panchayat__mandal__district__state__country'
        ).order_by(
            'panchayat__mandal__district__state__name',
            'panchayat__mandal__district__name',
            'panchayat__mandal__name',
            'panchayat__name',
            'name',
        )
