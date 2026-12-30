"""Keep discovery metadata next to each domain's declarations."""
from .tool_definition import Tool
from Tools import utilities as u, system_info as s


def register(registry):
    def add(fn, description, tags, **parameters):
        utility = fn.__module__ == u.__name__
        registry.register(Tool(fn.__name__, description, parameters, fn,
                               domain="utility" if utility else "system",
                               capability="utility.compute" if utility else "system.read",
                               tags=tuple(tags.split("|"))))

    add(u.get_datetime, "Current local date, time and weekday or IANA zone.",
        "time|today|date|weekday|clock|timezone|समय|तारीख|आज|बजे", timezone="IANA name such as Asia/Kolkata, or empty")
    add(u.calculate, "Compute bounded arithmetic, % means remainder.",
        "calculate|solve|plus|minus|multiply|divide|percent|math|गणना|जोड़", expression="Numeric expression using + - * / ^ % and parentheses")
    add(u.convert_units, "Convert length, weight, temperature, storage or duration.",
        "convert|conversion|kg|lb|celsius|fahrenheit|miles|km|cm|gb|बदलो|किलो",
        value="Numeric quantity", source="Unit symbol e.g. kg, lb, ft, m, C, F, GB, GiB", target="Destination symbol")
    add(s.get_system_info, "OS, processor, architecture and installed RAM.",
        "hardware|specs|specifications|processor|system info|operating system|cpu|ram|प्रोसेसर")
    add(s.get_system_usage, "Live CPU and memory utilization.",
        "cpu|ram|usage|utilization|system load|रैम")
    add(s.get_battery_status, "Battery percentage and power connection.",
        "battery|charging|plugged|बैटरी|चार्ज")
    add(s.get_disk_usage, "Home drive capacity and available storage.",
        "disk|drive|storage|free space|डिस्क|स्टोरेज")
