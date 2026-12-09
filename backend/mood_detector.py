import re

MOOD_PATTERNS = (
    ("mind_bending", re.compile(r"(?<!\w)(?:mind[-\s]?blowing|mind[-\s]?bending|mindblowing|mindbending|zabardast|dhamakedaar|dhamakedar|intense|mind\s+hil|जबरदस्त|दमदार)(?!\w)", re.I), "mind-blowing intense movies"),
    ("relaxed", re.compile(r"(?<!\w)(?:relax|relaxing|chill|light[-\s]?hearted|feel[-\s]?good|halka[-\s]?phulka|halka|phulka|halki|aaram|thak|हल्का|हल्की|आराम)(?!\w)", re.I), "light-hearted relaxing movies"),
    ("motivational", re.compile(r"(?<!\w)(?:motivational|inspiring|inspirational|prerak|motivate|mood[-\s]?off|mood\s+low|low\s+mood|feeling\s+low|udaas|उदास|मूड\s+ऑफ|प्रेरक|प्रेरणा)(?!\w)", re.I), "motivational inspiring movies"),
    ("fun", re.compile(r"(?<!\w)(?:fun|funny|comedy|comedies|hilarious|humorous|maza|mazaa|hasi|hasya|कॉमेडी|हास्य|मज़ा|मजा)(?!\w)", re.I), "funny comedy movies"),
    ("suspenseful", re.compile(r"(?<!\w)(?:thriller|suspense|suspenseful|mystery|rahasya|थ्रिलर|सस्पेंस|रहस्य)(?!\w)", re.I), "thriller suspense movies"),
    ("scary", re.compile(r"(?<!\w)(?:horror|scary|haunted|bhoot|darr|dar|हॉरर|डर|भूत)(?!\w)", re.I), "horror scary movies"),
    ("action", re.compile(r"(?<!\w)(?:action|action[-\s]?packed|एक्शन)(?!\w)", re.I), "action movies"),
    ("emotional", re.compile(r"(?<!\w)(?:sad|emotional|emotion|bhavuk|tearjerker|tears|rula|भावुक|भावना|रुला)(?!\w)", re.I), "emotional movies"),
    ("romantic", re.compile(r"(?<!\w)(?:romantic|romance|love\s+story|pyaar|prem|रोमांटिक|रोमांस|प्रेम|प्यार)(?!\w)", re.I), "romantic movies"),
)

MOOD_LABELS = {
    "fun": "fun",
    "relaxed": "relaxed",
    "scary": "scary",
    "emotional": "emotional",
    "mind_bending": "mind-bending",
    "motivational": "motivational",
    "action": "action",
    "romantic": "romantic",
    "suspenseful": "suspenseful",
}


def detect(text):
    value = str(text or "")
    if not value.strip():
        return None
    matches = []
    for mood, pattern, query in MOOD_PATTERNS:
        hit = pattern.search(value)
        if hit:
            matches.append((mood, hit.group(0), query))
    if not matches:
        return None
    queries = list(dict.fromkeys(match[2] for match in matches))[:3]
    terms = list(dict.fromkeys(match[1] for match in matches))
    return {
        "mood": matches[0][0],
        "moods": [match[0] for match in matches],
        "label": MOOD_LABELS[matches[0][0]],
        "query": " ".join(queries),
        "confidence": round(min(0.95, 0.7 + 0.08 * (len(matches) - 1)), 2),
        "matched_terms": terms,
    }
