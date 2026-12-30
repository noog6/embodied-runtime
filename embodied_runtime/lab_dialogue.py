"""Shared operator language. Only a whole, explicit request can change a lot."""
import os
import re
import shlex

from .inventory_query import _AGGREGATE

HELP = ('No changes. Try "Inventory: I received 2 servos in Drawer A", "Find servos in inventory", '
        '"Inventory: mark servos as tested-good", or "How many spares?". '
        'Use one whole lot per request. Supply its exact name or ID.')
NUMBERS = "zero one two three four five six seven eight nine ten eleven twelve".split()
FIELD = r"([\w][\w .+#()/-]{0,79})"
COUNT = r"([0-9]{1,4}|" + "|".join(NUMBERS) + ")"
UNSAFE = re.compile(
    r"\b(?:if|unless|except|but|maybe|possibly|probably|either|or|and|then|instead|"
    r"never|no|less|until|when|not|don't|ignore|cancel|actually|approximately|about|around|some|another|"
    r"failed|broken|passed|mixed|only|without|minus|plus)\b|[.!?] ", re.I)


def count(value):
    return int(value) if value.isascii() and value.isdigit() else NUMBERS.index(value.lower())


def parse(message):
    """Return a typed broker command, an invitation to clarify, or ordinary chat."""
    text = re.sub(r"^(?:hey )?cog[,! ]+\s*", "", message.strip(), flags=re.I)
    text = re.sub(r"^please +", "", text, flags=re.I)
    prefix = re.match(r"(?:lab )?inventory\s*[:,]\s*", text, re.I)
    if prefix:
        text = text[prefix.end():]
    question = text.rstrip(".?! ").casefold()
    if _AGGREGATE.fullmatch(question):
        return "lab available"
    if question in ("list inventory", "show inventory", "show my inventory",
                    "what's in inventory", "what is in inventory"):
        return "lab browse"
    match = re.fullmatch(r"(?:find|locate|where (?:is|are)) (.+?) in (?:my |the )?inventory[?.]?", text, re.I)
    if match:
        return shlex.join(["lab", "lookup", match[1]])
    if prefix:
        match = re.fullmatch(r"(?:find|locate|where (?:is|are)) (.+?)[?.]?", text, re.I)
        if match:
            return shlex.join(["lab", "lookup", match[1]])
    # An ordinary statement about a delivery is not permission to mutate.
    direct = re.fullmatch(r"add (.+?) to (?:my |the )?inventory (in|at) (.+)", text, re.I)
    if direct:
        text = f"add {direct[1]} {direct[2]} {direct[3]}"
    if not prefix and not direct:
        if re.search(r"\b(?:inventory|spare count|spare units|spare components)\b", text, re.I):
            return HELP
        return None
    if not message.isprintable() or len(message) > 320 or "?" in text:
        return HELP
    text = re.sub(r"[.!] +(?:they['’]re|they are|it is|it's) in ", " in ", text, flags=re.I)
    text = text.removesuffix(".")
    if UNSAFE.search(text):
        return HELP
    match = re.fullmatch(r"(?:(?:i |we )?(?:just )?received?|add) "+COUNT+" "+FIELD+
                         r" (?:in|into|at) "+FIELD, text, re.I)
    if match:
        n, name, location = match.groups()
        if (1 <= count(n) <= 1000 and not re.search(r"\b(in|into|at)\b", name, re.I)
                and not re.fullmatch(r"them|it|these|those|more", name, re.I)
                and not re.search(r"\b(?:add|receive|update|remove|delete|assign|move)\b", location, re.I)):
            return shlex.join(["lab", "receive", str(count(n)), name, location])
    if prefix:
        for pattern, key, fixed in (
            ("mark "+FIELD+r" as (tested-good|untested|defective)", "condition", None),
            ("assign "+FIELD+" to "+FIELD, "assignment", None),
            ("unassign "+FIELD, "assignment", ""),
            ("move "+FIELD+" to "+FIELD, "location", None),
            ("set quantity of "+FIELD+" to "+COUNT, "quantity", None),
        ):
            match = re.fullmatch(pattern, text, re.I)
            if match:
                selector = match[1]
                value = fixed if fixed is not None else match[2]
                if key == "quantity":
                    value = str(count(value))
                if re.fullmatch("it|them|these|those|all|everything", selector, re.I):
                    return HELP
                return shlex.join(["lab", "amend", selector, key, value])
    return HELP


async def sms(profile, message):
    """No SMS-to-broker route, including when legacy console parsing is enabled."""
    if profile != "cog" or os.getenv("LAB_CONVERSATION") not in ("console", "both"):
        return None
    words = message.body.casefold().split(maxsplit=2)
    if words[:1] == ["lab"] and (len(words) == 1 or words[1] in {
            "available", "status", "list", "find", "receipt", "update", "receive",
            "help", "lookup", "browse", "amend", "intake", "recent", "draft",
            "finish", "facts", "totals"}):
        return "Direct commands are console-only. Tell me what you need in your own words."
    return None
