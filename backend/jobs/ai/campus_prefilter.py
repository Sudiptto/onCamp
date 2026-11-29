"""Drops accounts that obviously belong to another college before the AI sees them."""

import re
from typing import Any

# if any of these show up we keep the account, even when another school is named too.
# bcc.hunter (Burmese Culture Club) is the reason this goes first, BCC is also Bronx CC
HUNTER_SIGNALS = (
    r"hunter",
    r"silberman",
    r"brookdale",
    r"roosevelt\s*house",
)

# add a line here for a new college. matched against the lowercased full name and the
# username with . and _ stripped, so "john jay" and "johnjay" both hit
OTHER_COLLEGES: dict[str, tuple[str, ...]] = {
    "john_jay": (r"john\s*jay", r"^jjc"),
    "ccny": (r"ccny", r"city\s*college"),
    "queens": (r"queens\s*college",),
    "baruch": (r"baruch",),
    # bcstudentgov is Brooklyn College, handle only says BC
    "brooklyn": (r"brooklyn\s*college", r"^bcstudentgov"),
    "lehman": (r"lehman\s*college",),
    # york on its own is fine as long as it isn't "New York" (or Yorkville, we're in it)
    "york": (r"(?<!new)(?<!new )york(?!ville)",),
    "csi": (r"college\s*of\s*staten\s*island", r"staten\s*island"),
    "city_tech": (r"city\s*tech", r"college\s*of\s*technology"),
    "medgar_evers": (r"medgar\s*evers",),
    "macaulay": (r"macaulay",),
    "bmcc": (r"bmcc", r"borough\s*of\s*manhattan\s*community"),
    "bronx_cc": (r"bronx\s*community",),
    "hostos": (r"hostos",),
    "laguardia": (r"la\s*guardia",),
    "kingsborough": (r"kingsborough", r"kcc"),
    "queensborough": (r"queensborough",),
    "guttman": (r"guttman",),
    "grad_center": (r"graduate\s*center",),
}
# non-CUNY schools (NYU, Columbia...) aren't here, the prompt still handles those


def _texts(account):
    name = str(account.get("full_name") or "").lower()
    handle = str(account.get("username") or "").lower().replace(".", "").replace("_", "")
    return [name, handle]


def other_college(account: dict[str, Any]) -> str | None:
    texts = _texts(account)
    if any(re.search(p, t) for p in HUNTER_SIGNALS for t in texts):
        return None
    for college, patterns in OTHER_COLLEGES.items():
        if any(re.search(p, t) for p in patterns for t in texts):
            return college
    return None


def split_other_colleges(candidates):
    """Returns (keep, dropped). dropped items also get a matched_college key."""
    keep, dropped = [], []
    for item in candidates:
        college = other_college(item)
        if college:
            dropped.append({**item, "matched_college": college})
        else:
            keep.append(item)
    return keep, dropped
