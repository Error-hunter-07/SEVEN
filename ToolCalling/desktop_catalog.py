"""Desktop capabilities are available only on Windows."""
import sys
from .tool_definition import Tool
from .execution_policies.external import ExternalAction
from Tools import desktop as d


def register(registry):
    def add(fn, capability, description, tags, **parameters):
        policy = None if capability.endswith(".read") else ExternalAction()
        registry.register(Tool(fn.__name__, description, parameters, fn, policy,
                               domain="desktop", capability=capability, tags=tuple(tags.split("|")),
                               enabled=sys.platform == "win32", validate=d.validate))

    add(d.open_application, "application.launch", "Launch a known Windows application.",
        "launch|open|notepad|calculator|paint|खोलो", app="notepad, calculator or paint")
    add(d.open_folder, "folder.open", "Open a local user folder.",
        "folder|downloads|documents|pictures|videos|music|फ़ोल्डर|फोल्डर",
        folder="downloads, documents, pictures, music, videos or desktop")
    add(d.open_url, "url.open", "Open an HTTP(S) URL in the browser with approval.",
        "http|https|website|browser|url|वेबसाइट", url="Full http:// or https:// URL")
    add(d.get_volume, "audio.read", "Read master volume and mute state.",
        "volume|sound|वॉल्यूम|आवाज़")
    add(d.set_volume, "audio.control", "Set master volume without changing mute.",
        "volume|louder|quieter|वॉल्यूम|आवाज़", percent="Integer 0 through 100")
    add(d.control_media, "audio.control", "Send a media key. Toggle switches play/pause.",
        "music|song|pause|track|media|गाना", action="toggle, next, previous or stop")
    add(d.read_clipboard, "clipboard.read", "Read clipboard text with approval. May enter history.",
        "clipboard|copied|क्लिपबोर्ड")
    add(d.write_clipboard, "clipboard.write", "Replace clipboard text after approval.",
        "clipboard|copy|कॉपी", text="Plain text up to 512 characters")
    add(d.show_notification, "notification.show", "Show a Windows toast immediately.",
        "notify|notification|toast|सूचना", text="Notification up to 512 characters")
