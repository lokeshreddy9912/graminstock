"""URL routes for the geography app.

Country/State/District/Mandal/Panchayat/Village (this app's models) are
mostly consumed as plain foreign keys and dropdown data by other apps'
views (e.g. Village.for_dropdown() in the shopkeeper signup form), not
through any view of this app's own -- nearest-village/ below is the one
exception, a small geography-owned lookup the signup map calls to
pre-select a likely village from a GPS fix.
"""
from django.urls import path

from . import views

app_name = 'geography'

urlpatterns = [
    path('geography/nearest-village/', views.nearest_village_api_view, name='nearest_village'),
]
