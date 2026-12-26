"""Fixed texts from knowledge/messages.json, and the simple rules that pick one without calling the AI."""
import json
import re
from pathlib import Path

from . import config, office

GREETING = re.compile(
    r"(hi+|hello+|hey+|hlo|hola|namaste|namaskar|नमस्ते|नमस्कार|हेलो|हैलो|हाय|good (morning|afternoon|evening))"
    r"( (sir|ma'?am|madam|mam|there|team|ji|जी|सर|मैम))*", re.I)
PERSON = r"(human|real person|person|agent|counsell?ors?|advis[eo]r|someone|somebody|representative|staff|insaan|kisi|काउंसलर|इंसान|आदमी)"
WANTS_HUMAN = re.compile(
    rf"\b(talk|speak|chat|connect( me)?) (to|with) (an? |the |your |any )*{PERSON}"
    rf"|{PERSON}\s*(se|से)\s*(baat|bat|बात)"
    rf"|\bcall me\b|\b(call|callback) (kar ?(do|dijiye|na|en|ein))\b|कॉल (करें|करो|कीजिए|कर दो)", re.I)
ONLY_PERSON = re.compile(rf"(an? )?{PERSON}( please| pls)?", re.I)
REFUSES = re.compile(r"\b(don'?t|do not|no need to)\b", re.I)


def load() -> dict:
    return json.loads(Path(config.MESSAGES_PATH).read_text(encoding="utf-8"))


def language(text: str) -> str:
    return "hi" if re.search(r"[\u0900-\u097F]", text) else "en"


def message(key: str, lang: str) -> str:
    return load()[key][lang].replace("{next_open}", office.next_open(lang))


def quick_reply(name: str, lang: str) -> str | None:
    entry = load()["quick_replies"].get(name)
    if not entry:
        return None
    text = entry[lang]
    if name == "counselling" and config.BOOKING_URL:
        text += "\n\n" + ("Or pick a free time here: " if lang == "en" else "या यहाँ खाली समय चुनें: ") + config.BOOKING_URL
    return text


def greeting(lang: str) -> str:
    text = message("greeting", lang)
    return text if office.is_open() else f"{text}\n\n{message('greeting_closed', lang)}"


def buttons(lang: str) -> list[tuple[str, str]]:
    return list(load()["buttons"][lang].items())


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s'\u0900-\u097F]", " ", text.replace("’", "'"))).strip()


def is_greeting(text: str) -> bool:
    return bool(GREETING.fullmatch(_plain(text)))


def wants_human(text: str) -> bool:
    plain = _plain(text)
    if ONLY_PERSON.fullmatch(plain):
        return True
    return bool(WANTS_HUMAN.search(plain)) and not REFUSES.search(plain)
