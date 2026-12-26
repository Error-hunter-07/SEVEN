"""Use vector similarity to find candidates, then compare the claims themselves."""
import re
from dataclasses import dataclass
from enum import Enum


class Decision(Enum):
    SAME = "same"
    CORRECTION = "correction"
    SEPARATE = "separate"
    REVIEW = "review"


_NEGATIVE = re.compile(r"\b(?:does not|doesn't|do not|no longer|not|never)\b")
# Only infer replacement from a changed number for a single-valued claim.
_SCALAR = re.compile(r"\b(?:budget|salary|height|weight|age|limit|price|capacity|rent|balance)\b")
_NUMBER = re.compile(r"(?<!\w)\d+(?:\.\d+)?(?!\w)")


def normalize(text):
    text = str(text or "").casefold().strip().rstrip(".!")
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    text = re.sub(r"\b(?:currently|now|actually)\b", "", text)
    text = re.sub(r"\b(?:prefers|prefer)\b", "prefer", text)
    text = re.sub(r"\b(?:likes?|enjoys?)\b", "like", text)
    text = re.sub(r"\bdislikes?\b", "not like", text)
    return " ".join(text.split())


@dataclass(frozen=True)
class Claim:
    text: str
    meta: dict

    @property
    def identity(self):
        return tuple(normalize(self.meta.get(key)) for key in
                     ("subject", "attribute", "scope", "unit", "period"))

    @property
    def frame(self):
        text = _NEGATIVE.sub("", normalize(self.text))
        return " ".join(_NUMBER.sub("#", text).split())


def compare(old, new):
    a, b = old.meta, new.meta
    left, right = normalize(old.text), normalize(new.text)
    if any(x and y and x != y for x, y in zip(old.identity, new.identity)):
        return Decision.SEPARATE
    structured = all(old.identity[:2]) and old.identity == new.identity
    polarity = {a.get("polarity"), b.get("polarity")} == {"positive", "negative"}
    negated = bool(_NEGATIVE.search(left)) != bool(_NEGATIVE.search(right))
    numbers = _NUMBER.findall(left) != _NUMBER.findall(right)
    changed = bool(a.get("value") and b.get("value") and normalize(a["value"]) != normalize(b["value"]))
    if left == right and not (polarity or changed):
        return Decision.SAME
    same_category = a.get("category") == b.get("category")
    if structured and b.get("correction") and (changed or numbers or negated or polarity):
        return Decision.CORRECTION
    if old.frame == new.frame and same_category:
        scalar_change = (numbers and len(_NUMBER.findall(left)) == 1
                         and _SCALAR.search(left) and same_category)
        if negated or scalar_change:
            return Decision.CORRECTION
        if numbers or polarity or changed:
            return Decision.REVIEW
    if structured and a.get("value") and b.get("value") and not (changed or numbers or polarity or negated):
        return Decision.SAME
    if structured and (changed or numbers or polarity or negated):
        return Decision.REVIEW
    return Decision.SEPARATE


def candidates(db, text):
    # Older vector backends only expose a nearest-neighbour lookup.
    if callable(getattr(type(db), "search", None)):
        return [r for r in db.search(text, k=12) if r["score"] <= 0.35]
    hit = db.find_duplicate(text, threshold=0.35)
    return [hit] if hit else []
