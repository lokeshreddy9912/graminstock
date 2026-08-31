from decimal import Decimal

from django import forms

from apps.common.validators import parse_lat_lng
from .models import Address


class AddressForm(forms.ModelForm):
    """Shared by add_address_view and edit_address_view (apps.accounts.
    views.addresses) -- the two used to hand-parse the same POST fields
    independently. `customer` is deliberately not in Meta.fields: it
    comes from the logged-in session, never from the request body, so
    the view sets it itself on the unsaved instance (see save(commit=False)
    at each call site).

    label/latitude/longitude override the ModelForm's auto-generated
    fields to keep this app's existing *tolerant* handling of bad input
    -- an unrecognized label silently falls back to 'other', and an
    invalid/partial lat-lng pair is silently dropped rather than
    rejecting the whole submission (see parse_lat_lng, used the same way
    everywhere else coordinates are parsed in this app). Django's
    default ModelForm fields for these (a ChoiceField restricted to
    LABEL_CHOICES, and DecimalFields that reject out-of-range/malformed
    values) would instead fail validation outright -- a real behavior
    change from what's there today, not just a refactor -- so those are
    deliberately swapped for plain CharFields with custom cleaning
    below."""

    class Meta:
        model = Address
        fields = ['label', 'full_address', 'latitude', 'longitude']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['label'] = forms.CharField(required=False)
        self.fields['latitude'] = forms.CharField(required=False)
        self.fields['longitude'] = forms.CharField(required=False)
        # required=False here too: the model field itself is still
        # required (blank=False, the default), but that check happens at
        # the model level in _post_clean() below -- turning it off at
        # the form-field level just means Django's own generic "This
        # field is required." doesn't short-circuit before
        # clean_full_address() runs and raises its own message. A
        # 3-space submission also needs to reach clean_full_address():
        # CharField strips whitespace before validating, and an
        # already-required field rejects the stripped-empty result
        # right there, same short-circuit problem.
        self.fields['full_address'].required = False

    def clean_label(self):
        label = self.cleaned_data.get('label') or 'other'
        if label not in dict(Address.LABEL_CHOICES):
            label = 'other'
        return label

    def clean_full_address(self):
        full_address = self.cleaned_data.get('full_address', '').strip()
        if not full_address:
            raise forms.ValidationError("Please enter an address")
        return full_address

    def clean(self):
        cleaned = super().clean()
        # Raw self.data, not cleaned_data -- parse_lat_lng does its own
        # parsing/range-checking and is the single source of truth for
        # what counts as valid, same as every other view that touches
        # coordinates.
        latitude, longitude = parse_lat_lng(self.data.get('latitude'), self.data.get('longitude'))
        # parse_lat_lng returns plain floats. A ModelForm's _post_clean()
        # calls the model instance's own full_clean(), which -- unlike a
        # plain .save()/.objects.create(), neither of which validate at
        # all -- runs DecimalField's validators; Decimal(a_float) keeps
        # the float's exact binary representation (e.g. 17.4 becomes
        # ...998578914528...), blowing past decimal_places=6. Round to
        # the field's own precision through a string first so this
        # form's is_valid() doesn't reject perfectly ordinary input that
        # the old .create()-based code never had a problem with.
        cleaned['latitude'] = Decimal(str(round(latitude, 6))) if latitude is not None else None
        cleaned['longitude'] = Decimal(str(round(longitude, 6))) if longitude is not None else None
        return cleaned

    def save(self, commit=True):
        address = super().save(commit=False)
        address.latitude = self.cleaned_data['latitude']
        address.longitude = self.cleaned_data['longitude']
        if commit:
            address.save()
        return address
