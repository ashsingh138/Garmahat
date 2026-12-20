"""Make area names comparable, so "सेक्टर 15", "सेक्टर १५", "सेक्टर पंद्रह" and "सेक्टर फिफ्टीन" match."""
import re
import unicodedata

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_SEPARATORS = re.compile(r"[\s\-_.,;:!?'\"()/\\।]+")


def _simplify(text: str) -> str:
    """Remove spelling differences that do not change the word: nukta (फ़ / फ) and पाँच / पांच."""
    text = unicodedata.normalize("NFD", text).replace("\u093c", "").replace("\u0901", "\u0902")
    return text.translate(_DEVANAGARI_DIGITS).lower()


# Transcribe often writes numbers as words. Hindi 1-99, in order:
_HINDI = """
एक दो तीन चार पांच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस बीस
इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस
इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस
इकतालीस बयालीस तैंतालीस चवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास पचास
इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ साठ
इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर
इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उन्यासी अस्सी
इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी नब्बे
इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे
"""
# English numbers as Transcribe spells them in Hindi script.
_ENGLISH = {
    "वन": 1, "टू": 2, "थ्री": 3, "फोर": 4, "फाइव": 5, "सिक्स": 6, "सेवन": 7, "एट": 8, "नाइन": 9,
    "टेन": 10, "इलेवन": 11, "ट्वेल्व": 12, "थर्टीन": 13, "फोर्टीन": 14, "फिफ्टीन": 15,
    "सिक्सटीन": 16, "सेवनटीन": 17, "एटीन": 18, "नाइनटीन": 19,
}
# Other spellings Transcribe uses for the same English words.
_ENGLISH.update({"त्वो": 2, "ट्वो": 2, "तू": 2, "त्री": 3, "फॉर": 4, "सैवन": 7, "ऐट": 8})
_ENGLISH_TENS = {
    "ट्वेंटी": 20, "थर्टी": 30, "फोर्टी": 40, "फिफ्टी": 50,
    "सिक्सटी": 60, "सेवेंटी": 70, "एटी": 80, "नाइंटी": 90,
    "ट्वेन्टी": 20, "फॉर्टी": 40, "सिक्स्टी": 60, "सेवन्टी": 70, "एट्टी": 80, "नाइन्टी": 90,
}

_NUMBERS = {_simplify(word): number for number, word in enumerate(_HINDI.split(), start=1)}
_NUMBERS.update({_simplify(word): number for word, number in {**_ENGLISH, **_ENGLISH_TENS}.items()})
_NUMBERS.update({"पन्द्रह": 15, "छः": 6})
_TENS = {_simplify(word) for word in _ENGLISH_TENS}


def normalize_area(text: str) -> str:
    # Only separators are removed. Devanagari vowel signs must stay, or words would change.
    words = [word for word in _SEPARATORS.split(_simplify(text)) if word]
    result = []
    open_tens = False  # True right after "ट्वेंटी", so that "ट्वेंटी वन" becomes 21
    for word in words:
        number = _NUMBERS.get(word)
        if number is not None and open_tens and number < 10:
            result[-1] = str(int(result[-1]) + number)
        else:
            result.append(word if number is None else str(number))
        open_tens = word in _TENS
    return "".join(result)


def merge_key(area: str, landmark):
    """Reports with the same key describe the same place. No landmark means no key: we never guess."""
    landmark_part = normalize_area(landmark) if landmark else ""
    return f"{normalize_area(area)}|{landmark_part}" if landmark_part else None
