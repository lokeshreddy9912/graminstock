from django.contrib import admin

from .models import Country, State, District, Mandal, Panchayat, Village


@admin.register(Country)
class CountryAdmin(admin.ModelAdmin):
    list_display = ['name']
    search_fields = ['name']


@admin.register(State)
class StateAdmin(admin.ModelAdmin):
    list_display = ['name', 'country']
    list_filter = ['country']
    search_fields = ['name']


@admin.register(District)
class DistrictAdmin(admin.ModelAdmin):
    list_display = ['name', 'state']
    list_filter = ['state__country', 'state']
    search_fields = ['name']


@admin.register(Mandal)
class MandalAdmin(admin.ModelAdmin):
    list_display = ['name', 'district']
    list_filter = ['district__state', 'district']
    search_fields = ['name']


@admin.register(Panchayat)
class PanchayatAdmin(admin.ModelAdmin):
    list_display = ['name', 'mandal']
    list_filter = ['mandal__district', 'mandal']
    search_fields = ['name']


@admin.register(Village)
class VillageAdmin(admin.ModelAdmin):
    list_display = ['name', 'panchayat', 'mandal', 'district', 'state']
    list_filter = ['panchayat__mandal__district', 'panchayat__mandal']
    search_fields = ['name']
