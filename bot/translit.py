"""Uzbek Cyrillic → Uzbek Latin transliteration (official 1995 alphabet).

Used to generate the Latin-script interface from the Cyrillic one, and to show
admin-written Cyrillic descriptions to users who chose Latin script.
"""

_VOWELS = set("аеёиоуўэюяы")
_MAP = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "ж": "j", "з": "z",
    "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "x",
    "ы": "i", "э": "e", "қ": "q", "ҳ": "h", "ё": "yo", "ю": "yu", "я": "ya",
    "ч": "ch", "ш": "sh", "щ": "sh", "ў": "oʻ", "ғ": "gʻ", "ъ": "ʼ", "ь": "",
}


def _latin(low: str, prev: str) -> str:
    prev_low = prev.lower()
    if low == "е":
        # "ye" at the start of a word and after vowels / hard and soft signs.
        if not prev.isalpha() or prev_low in _VOWELS or prev_low in "ъь":
            return "ye"
        return "e"
    if low == "ц":
        return "ts" if prev_low in _VOWELS else "s"
    return _MAP[low]


def cyr_to_lat(text: str) -> str:
    out: list[str] = []
    prev = ""
    for index, char in enumerate(text):
        low = char.lower()
        if low in _MAP or low in ("е", "ц"):
            latin = _latin(low, prev)
            if latin and char != low:  # uppercase source letter
                nxt = text[index + 1] if index + 1 < len(text) else ""
                all_caps = (nxt.isalpha() and nxt.isupper()) or (
                    not nxt.isalpha() and prev.isalpha() and prev.isupper()
                )
                latin = latin.upper() if all_caps else latin[0].upper() + latin[1:]
            out.append(latin)
        else:
            out.append(char)
        prev = char
    return "".join(out)
