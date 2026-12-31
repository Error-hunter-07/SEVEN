"""Constrain unambiguous requests to their exact approved action and arguments."""
from dataclasses import dataclass
from datetime import date
import re

from ToolCalling.selector import current_store_offer


@dataclass(frozen=True)
class FixedAction:
    name: str
    arguments: dict
    disabled: str
    answer_rule: str = ""


def normalized(query):
    text = " ".join(query.casefold().replace("’", "'").split()).strip(" ?!.")
    return re.sub(r"[, ]+seven$", "", text)


def repeat_news(query):
    return re.fullmatch(
        r"(?:what (?:was|is) the result of (?:the )?news|repeat (?:the )?(?:news|headlines))",
        normalized(query),
    )


def match(query):
    wiki = re.fullmatch(r"(?:please )?(?:search|check|look up)(?: on)? wikipedia (?:about |for )?(.+)",
                        query.strip(), re.I)
    if wiki:
        topic = wiki[1].strip()
        return FixedAction("search_wikipedia", {
            "query": topic, "language": "hi" if re.search(r"[\u0900-\u097f]", topic) else "en",
        }, "Wikipedia is off. Open Permissions, enable Wikipedia for this session, then ask again.")

    if current_store_offer(query) and re.match(
        r"(?i)^(?:what|which|tell me|show me|find|check)\b", query.strip()
    ):
        today = date.today().isoformat()
        return FixedAction(
            "web_search", {"query": f"Epic Games Store free games today {today}"},
            "I need web search to check the current giveaway. Enable Internet in Permissions and ask again.",
            f"Name only a giveaway verified active on {today}. If dates or titles are unclear, "
            "say the current offer could not be verified. Cite the supporting URL.",
        )

    if re.fullmatch(
        r"(?:(?:okay|please|seven)[, ]+)*(?:(?:tell me|show me|get|fetch|read|give me|what(?:'s|s| is) on|what are) )?"
        r"(?:some )?(?:the )?(?:(?:latest|breaking|current|today's|world) )?(?:news|headlines)"
        r"(?: today)?(?: (?:on|from) (?:the )?internet)?",
        normalized(query),
    ):
        return FixedAction("get_news", {"query": "world when:1d"},
                           "I don't have a live news source enabled. Open Permissions and enable Internet.",
                           "Report only the supplied headlines from Google News, India edition.")

    volume = re.fullmatch(
        r"(?:please\s+)?set\s+(?:the\s+)?(?:system\s+)?volume\s+(?:to\s+)?(\d{1,3})\s*(?:%|percent)?[.!]?",
        query.strip(), re.I,
    )
    if volume:
        return FixedAction("set_volume", {"percent": int(volume[1])},
                           "Volume control is disabled. Check Permissions.")
