from django import template

register = template.Library()


@register.filter
def hm(minutes):
    """95 -> 1h 35m"""
    h, m = divmod(int(minutes or 0), 60)
    return f"{h}h {m}m" if h and m else f"{h}h" if h else f"{m}m"


@register.filter
def clock(seconds):
    s = int(seconds or 0)
    return f"{s // 3600}:{s % 3600 // 60:02}:{s % 60:02}"


@register.inclusion_tag("partials/korongo.html")
def korongo(mood="judge", hat="cap", color="#ffc21a", cls=""):
    return {"mood": mood, "hat": hat, "color": color, "cls": cls}


@register.inclusion_tag("partials/avatar.html")
def avatar(user, size=44):
    return {"p": user, "size": size}
