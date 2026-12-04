"""Identity of explicit construction material labels shared by PDF and Excel imports."""
import re

from ..rd.normalize import CLASS_RE, canon_class, canon_diameter, canon_mark
from .site_catalog import normalize

_CONCRETE = re.compile(r"^бетон\s+([bв]\s*\d+(?:[.,]\d+)?)$", re.I)
_WITH_DIAMETER = re.compile(r"^(арматура|муфта)\s+(.+?)\s+Ø(\d+)$", re.I)


def steel_class(value):
    token = str(value or "").strip()
    return canon_class(token) if CLASS_RE.fullmatch(token) else token.upper()


def material_identity(name):
    text = normalize(name)
    if match := _CONCRETE.fullmatch(text):
        return "бетон " + normalize(canon_class(match[1]).replace(",", "."))
    if match := _WITH_DIAMETER.fullmatch(canon_diameter(text)):
        identity = steel_class(match[2]) if match[1] == "арматура" else canon_mark(match[2])
        return f"{match[1]} {normalize(identity)} ø{match[3]}"
    return text
