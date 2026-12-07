"""Shared emoji filter helpers for matching selective emoji markers across models."""

from django.db.models import Q

EMOJI_VARIANTS = {
    'heart': ('❤️', '❤', '♥', '♥️'),
    'cross': ('❌', '✖', '✖️', '❎'),
    'tick': ('✅', '✔', '✔️', '☑', '☑️'),
    'star': ('⭐', '🌟'),
    'warning': ('⚠️', '⚠'),
}

# Also allow passing the emoji character itself as the query param value.
_CHAR_TO_KEY = {
    variant: key
    for key, variants in EMOJI_VARIANTS.items()
    for variant in variants
}


def resolve_emoji_variants(emoji_value: str) -> tuple[str, ...]:
    raw = (emoji_value or '').strip()
    if not raw:
        return ()
    key = _CHAR_TO_KEY.get(raw) or raw.lower()
    if key in EMOJI_VARIANTS:
        return EMOJI_VARIANTS[key]
    return (raw,)


def build_emoji_name_q(field_name: str, emoji_value: str) -> Q:
    variants = resolve_emoji_variants(emoji_value)
    if not variants:
        return Q()
    q = Q()
    for variant in variants:
        q |= Q(**{f'{field_name}__icontains': variant})
    return q
