"""The one account that runs the site. It studies like everyone else, but logs in with a password."""
from django.conf import settings

from .models import User, clean_reg


def is_owner_reg(reg):
    return bool(settings.OWNER_REG) and clean_reg(reg) == clean_reg(settings.OWNER_REG)


def ensure():
    """Turn the owner's account into an admin, or make it. A password that was already set is never touched."""
    if not settings.OWNER_REG:
        return None
    u, _ = User.objects.get_or_create(username=clean_reg(settings.OWNER_REG), defaults={"display_name": "Admin", "password": "!"})
    ready = u.password and u.has_usable_password()
    if ready and u.is_staff and u.is_superuser:
        return u
    if not ready:
        u.password = settings.OWNER_FIRST_PASSWORD  # also logs out anyone who was in with just the name and PIN
    u.is_staff = u.is_superuser = u.is_active = True
    u.pin, u.ban = "", ""
    u.save(update_fields=["password", "is_staff", "is_superuser", "is_active", "pin", "ban"])
    return u


def first_password(user):
    """Still on the password it was set up with?"""
    return user.password == settings.OWNER_FIRST_PASSWORD
