"""Research constraints derived only from the current user message."""
import re


def browser_requested(query):
    text = " ".join(query.casefold().split())
    if re.search(r"\b(?:how (?:to|do i|can i)|explain how|learn to)\b", text):
        return False
    if re.search(r"\b(?:never|without|don't|don’t|not|avoid|no)\b", text):
        return False
    return bool(re.search(
        r"\b(?:use|using|via|with) (?:the |your |a )?(?:browser|chromium|playwright|browse_page)\b"
        r"|^browse_page\b", text))


def research_tools(query):
    text = query.casefold()
    # Leave mixed local workflows to ordinary discovery.
    if re.search(r"\b(?:files?|desktop|folder|notes?|clipboard|save|download|remember|local|tasks?|reminders?|routines?|timers?)\b", text):
        return None
    if browser_requested(query):
        return {"browse_page"} if "https://" in text else {"web_search", "browse_page"}
    if re.search(r"\b(?:search (?:the )?(?:web|internet|online)|look up online|find (?:information|info|details) about)\b", text):
        return {"web_search", "read_webpage", "browse_page"}
    return None
