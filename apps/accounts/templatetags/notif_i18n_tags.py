from django import template

register = template.Library()


@register.filter
def notif_title(notification, language):
    """Usage: {{ n|notif_title:LANGUAGE_CODE }}"""
    return notification.localized_title(language)


@register.filter
def notif_message(notification, language):
    """Usage: {{ n|notif_message:LANGUAGE_CODE }}"""
    return notification.localized_message(language)