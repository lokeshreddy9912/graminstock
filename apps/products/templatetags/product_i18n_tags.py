from django import template
from django.utils.translation import get_language

register = template.Library()


@register.filter
def localized_name(product, language=None):
    """Usage: {{ product|localized_name }} or {{ product|localized_name:LANGUAGE_CODE }}"""
    if product is None:
        return ""
    return product.localized_name(language or get_language())