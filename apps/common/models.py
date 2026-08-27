"""Shared model mixins.

Not a models.Model subclass itself, and defines no fields -- just plain
Python methods -- so it doesn't touch either model's migration history.
"""
from django.contrib.auth.hashers import make_password, check_password


class PasswordHashingMixin:
    """set_password()/check_password() for account models (Customer,
    Shopkeeper) that manage their own hashed `password` field directly,
    independent of Django's own auth.User. Both models had byte-identical
    copies of these two methods.
    """

    def set_password(self, raw_password):
        self.password = make_password(raw_password)

    def check_password(self, raw_password):
        return check_password(raw_password, self.password)
