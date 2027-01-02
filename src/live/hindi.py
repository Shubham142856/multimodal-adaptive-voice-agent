"""Hindi, the everyday kind that shops speak: रिफंड, ऑर्डर and पेमेंट stay as they are.

The assistant does not translate. The model writes English, the gate compares each statement with a fact, and then the Hindi
sentence is built from those facts: from "delivered_on: 2026-12-28" and not from the English words. What has no Hindi here is
not said, and the model is asked to put it more simply. So a Hindi sentence can sound plain, but it cannot say anything that
is not on record. And a speaker of Hindi can check all there is to check by reading this one file.

Verbs are chosen so that they fit callers of any gender, and every thing that was bought is spoken of as "... वाला ऑर्डर",
because "आपकी साड़ी पहुँचेगी" and "आपका लैंप पहुँचेगा" would need the gender of every product in the shop.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping

from src.control.evidence import EvidenceSet, Fact
from src.control.gate import Claim

NUMBERS = """शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस
बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस
चालीस इकतालीस बयालीस तैंतालीस चौवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरेपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ
साठ इकसठ बासठ तिरेसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उन्यासी
अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे""".split()
MONTHS = "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split()
LETTERS = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "ए बी सी डी ई एफ़ जी एच आई जे के एल एम एन ओ पी क्यू आर एस टी यू वी डब्ल्यू एक्स वाई ज़ेड".split()))

# ── numbers ─────────────────────────────────────────────────────────────────


def in_words(n: int) -> str:
    out = []
    for size, name in ((10 ** 7, "करोड़"), (10 ** 5, "लाख"), (1000, "हज़ार"), (100, "सौ")):
        if n >= size:
            out += [in_words(n // size), name]
            n %= size
    return " ".join([*out, NUMBERS[n]] if n or not out else out)


_COINS = {"₹": ("रुपया", "रुपये", "पैसे"), "$": ("डॉलर", "डॉलर", "सेंट"), "€": ("यूरो", "यूरो", "सेंट"), "£": ("पाउंड", "पाउंड", "पेंस")}
_SIGNS = {"USD": "$", "INR": "₹", "EUR": "€", "GBP": "£"}


def spoken(text: str) -> str:
    """Figures and order numbers written out, so that the voice cannot read them in another language."""
    def coins(m: re.Match[str]) -> str:
        whole, small, (one, many, cents) = int(m[2].replace(",", "")), int(m[3] or 0), _COINS[m[1]]
        return f"{in_words(whole)} {one if whole == 1 else many}" + (f" {in_words(small)} {cents}" if small else "")
    text = re.sub(r"([₹$€£])\s?(\d[\d,]*)(?:\.(\d\d))?(?!\d)", coins, text)
    text = re.sub(r"(?<![A-Za-z\d])([A-Z]{1,5})-?(\d{1,12})(?![A-Za-z\d])", lambda m: " ".join([*(LETTERS[c] for c in m[1]), *(NUMBERS[int(d)] for d in m[2])]), text)
    return re.sub(r"\d+", lambda m: in_words(int(m[0])), text)


def _money(v: Any, currency: str) -> str:
    whole, small = f"{float(v):.2f}".split(".")
    if currency == "INR" and len(whole) > 3:                     # 1,50,000
        head = re.sub(r"(?<=\d)(?=(?:\d\d)+$)", ",", whole[:-3])
        whole = f"{head},{whole[-3:]}"
    else:
        whole = f"{int(whole):,}"
    return _SIGNS.get(currency, currency + " ") + whole + (f".{small}" if int(small) else "")


def _day(iso: str) -> str:
    return f"{int(iso[8:10])} {MONTHS[int(iso[5:7]) - 1]}"


# ── what the caller says ────────────────────────────────────────────────────

def _bare(word: str) -> str:
    """Writers and recognisers disagree about dots and nasal signs: पाँच, पांच; छह, छः, छे."""
    return re.sub("[\u093c\u0901\u0902\u0903]", "", word.replace("ज़", "ज").replace("ड़", "ड").replace("फ़", "फ"))


_VALUE = {_bare(w): i for i, w in enumerate(NUMBERS)} | {"छे": 6, "छ": 6, "जीरो": 0, "वन": 1, "टू": 2, "थ्री": 3, "फोर": 4, "फाइव": 5, "सिक्स": 6, "सेवन": 7, "एट": 8, "नाइन": 9}
_LETTER = {_bare(w): c for c, w in LETTERS.items()} | {"जेड": "Z", "डब्लू": "W"} | {c: c for c in LETTERS}
_ALSO_WORDS = {"K", "G", "I", "O", "A", "E"}                      # के, जी, आई, ओ, ए and ई mean something on their own


def readable(text: str) -> str:
    """Order numbers and codes as they are written: "ऑर्डर के दो एक पाँच" is "ऑर्डर K215"."""
    words = text.split()
    out: list[str] = []
    i = 0
    while i < len(words):
        bare = _bare(words[i].strip(",.।?!"))
        letter = _LETTER.get(bare, "")
        digits, used = _run(words[i + 1:] if letter else words[i:])
        sure = len(digits) >= (2 if letter else 4) and (
            used > 1 or letter not in _ALSO_WORDS or not out or bool(re.search(r"(?:ऑर्डर|आर्डर|ओर्डर|ऑडर|नंबर|नम्बर|order|number)$", out[-1], re.I)) or words[i + 1][:1].isdigit())
        if sure:
            i += used + bool(letter)
            tail = re.search(r"[,.।?!]*$", words[i - 1])
            out.append(letter + digits + (tail[0] if tail else ""))
        else:
            out.append(words[i])
            i += 1
    return " ".join(out)


def _run(words: list[str]) -> tuple[str, int]:
    """The digits at the beginning, and how many words they took. "दो सौ सात" is 207 and "दो एक पाँच" is 215."""
    digits, whole, part, used = "", 0, None, 0
    for w in words:
        b = _bare(w.strip(",.।?!"))
        if b in ("सौ", "हजार") and part is not None:
            whole, part = whole + part * (100 if b == "सौ" else 1000), None
            big = True
        elif b.isascii() and b.isdigit() or b in _VALUE:
            if part is not None:
                digits += str(part)
            if b.isascii() and b.isdigit():
                digits += b
                part = None
            else:
                part = _VALUE[b]
        else:
            break
        used += 1
        if re.search(r"[.।?!]$", w):
            break
    if whole:
        return digits + str(whole + (part or 0)), used
    return digits + (str(part) if part is not None else ""), used


YES = re.compile(r"(?:जी[, ]+)?(?:हाँ|हां|हा|जी|ठीक है|ठीक|बिल्कुल|बिलकुल|ज़रूर|जरूर|ओके|अच्छा|करवा द|करा द|कर द|haan|han|haa|ji|theek|thik|bilkul|zaroor|jarur)(?![\u0900-\u097f\w])", re.I)
NO = re.compile(r"(?:जी[, ]+|ji[, ]+)?(?:नहीं|नही|ना|मत|रहने द|nahin|nahi|nai|na|mat|rehne)(?![a-z])", re.I)
PERSON = re.compile(r"(?:इंसान|इनसान|इन्सान|आदमी|व्यक्ति|मैनेजर|साथी|कर्मचारी|एजेंट|सुपरवाइज़र|सुपरवाइजर|किसी) से .{0,14}(?:बात (?:करनी|करना|करूँ|करूं|कर[ाव])|कनेक्ट|मिलवा)"
                    r"|\b(?:insaan|insan|aadmi|admi|vyakti|saathi|sathi|kisi) se .{0,14}baat (?:karn|kara|karw|karv)", re.I)

_BACK = re.compile(r"(?:पैसे|पैसा|paise|paisa|paisay) (?:\S+ )?(?:वापस|वापिस|wapas|wapis|vapas|vapis|waapas) (?:\S+ )?(?:चाहिए|चाहिये|कर|दे|दो|दि|chahiy?e|kar|de|do)|(?:रिफंड|रिफ़ंड|रिफन्ड|refund) (?:\S+ )?(?:चाहिए|चाहिये|कर|दे|दो|दि|chahiy?e|kar|de|do)\S*", re.I)


def wants_money_back(text: str) -> bool:
    """Said plainly enough to help the model with it. It only ever gets a note: what happens to money is decided by a colleague."""
    m = _BACK.search(text)
    return bool(m) and not re.search(r"नही|नहीं|मत|\b(?:nahi|nahin|nai|mat)\b", text, re.I) and "?" not in text


def breaths(text: str) -> list[str]:
    """Cut where a speaker would breathe, so that the first piece is ready early: after the thing that is spoken of, and between statements."""
    text = re.sub(r"(वाला ऑर्डर) (?=\S+ \S+)", r"\1, ", text)
    return [x for x in re.split(r"(?<=[।?,])\s+(?=.{9})", text) if x]


# ── what the assistant says ─────────────────────────────────────────────────

REFUND = {
    "waiting": "रिफंड के लिए एक साथी की मंज़ूरी बाकी है।",
    "approved": "रिफंड मंज़ूर हो गया है, लेकिन पैसे अभी नहीं भेजे गए हैं।",
    "executing": "रिफंड हुआ या नहीं, यह अभी चेक हो रहा है।",
    "unknown": "रिफंड हुआ या नहीं, यह अभी चेक हो रहा है।",
    "refused": "रिफंड की रिक्वेस्ट मंज़ूर नहीं हुई।",
    "too late": "अब रिफंड नहीं हो सकता, क्योंकि रिटर्न का समय निकल चुका है।",
    "failed": "रिफंड नहीं हो पाया।",
    "succeeded": "रिफंड हो गया है।",
}
_PERSON_Q = "क्या किसी साथी से आपकी बात करवाऊँ?"

# Sentences that state nothing about an order. The whole English sentence has to fit.
_TALK: tuple[tuple[str, str], ...] = tuple({
    r"The refund is waiting for a colleague to approve it": REFUND["waiting"],
    r"The refund has been approved, but the refund hasn't gone through yet": REFUND["approved"],
    r"I'm checking whether the refund went through": REFUND["unknown"],
    r"The refund request was declined": REFUND["refused"],
    r"It's too late for a refund, because the return window has closed": REFUND["too late"],
    r"The refund didn't go through": REFUND["failed"],
    r"The refund has gone through": REFUND["succeeded"],
    r"I've asked a colleague to approve the refund": "रिफंड की मंज़ूरी के लिए एक साथी को बता दिया गया है।",
    r"I'll tell you as soon as there's an answer": "जवाब मिलते ही आपको यहीं बताया जाएगा।",
    r"I can't confirm that yet": "इसकी पुष्टि अभी नहीं हो सकती।",
    r"(?:I'm sorry, (?:but )?|Sorry, (?:but )?|Unfortunately, )?(?:No, )?I(?: am|'m)? (?:can't|cannot|not able to|unable to) (?:confirm|promise|guarantee|say|tell)\b[^?]*": "इसकी पुष्टि अभी नहीं हो सकती।",
    r"(?:And )?(?:Anything|Something) else\b[^?]*\?": "बताइए, और क्या मदद चाहिए?",
    r"(?:If|Just let me know if) (?:you need|there's|there is) anything else\b[^?]*": "और कुछ पूछना हो तो बताइए।",
    r"One moment": "एक मिनट।",
    r"I'm putting you through to a colleague now": "अब एक साथी आपसे बात करेंगे।",
    r"I'm having trouble on my side": "हमारी तरफ़ कुछ दिक़्क़त आ रही है।",
    r"I can put you through to a person": "किसी साथी से आपकी बात करवाई जा सकती है।",
    r"Let me (?:check|look|see|find|pull)\b.*": "एक मिनट, अभी देखते हैं।",
    r"Thank you, (?P<who>[^,.]+)\. What can I do for you\?": "धन्यवाद, {who} जी। बताइए, क्या मदद चाहिए?",
    r"This is (?P<who>[^,.]+) again\. Is there anything else I can help with\?": "{who} फिर से आपके साथ है। क्या और कोई मदद चाहिए?",
    r"To look at an order, I need its order number first": "ऑर्डर देखने के लिए पहले उसका ऑर्डर नंबर बताइए।",
    r"I need the order number for that\. What is it\?": "इसके लिए ऑर्डर नंबर चाहिए। नंबर क्या है?",
    r"To talk about an order, please open this call from your account in the store": "ऑर्डर के बारे में बात करने के लिए, स्टोर में अपने अकाउंट से यह कॉल खोलिए।",
    r"If that order is in our records, a code is on its way to the email or phone that belongs to it": "अगर यह ऑर्डर हमारे रिकॉर्ड में है, तो उससे जुड़े ईमेल या फ़ोन पर एक कोड भेजा गया है।",
    r"Please read me the six digits, or type them": "छह अंकों का कोड बोलिए, या टाइप कीजिए।",
    r"That code is not right, or it is too old": "यह कोड सही नहीं है, या पुराना हो गया है।",
    r"Please try again, or ask for a new one": "फिर से कोशिश कीजिए, या नया कोड माँगिए।",
    r"I didn't get six digits": "पूरे छह अंक नहीं मिले।",
    r"Please say them one by one, or type them": "एक-एक करके बोलिए, या टाइप कीजिए।",
    r"No more codes can be sent for this order at the moment": "इस ऑर्डर के लिए अभी और कोड नहीं भेजे जा सकते।",
    r"I can't reach our records at the moment": "अभी हमारे रिकॉर्ड नहीं खुल रहे हैं।",
    r"Are you still there\?": "क्या आप लाइन पर हैं?",
    r"I'll end the call here": "यह कॉल यहीं ख़त्म हो रही है।",
    r"(?:Goodbye|Bye|Have a (?:good|nice|great) day).*": "नमस्ते।",
    r"A colleague has been told": "एक साथी को बता दिया गया है।",
    r"I'm still here if you need anything else": "तब तक और कुछ पूछना हो तो पूछिए।",
    r"Thank you, your photo has arrived": "धन्यवाद, आपकी फ़ोटो मिल गई है।",
    r"I've told a colleague that you would like to talk to a person": "एक साथी को बता दिया गया है कि आपको किसी से बात करनी है।",
    r"I can't answer that myself": "इसका जवाब मेरे पास नहीं है।",
    # the ways in which the model says a few harmless things
    r"(?:I'm|I am) (?:very |so |really )?sorry(?: (?:about|for|to hear|that)\b[^?]*)?|(?:My )?apologies.*|Sorry(?: about that)?": "माफ़ कीजिए।",
    r"(?:Thank you|Thanks)(?: (?:for|very much|so much)\b[^?]*)?(?:, [A-Z]\w+)?": "धन्यवाद।",
    r"(?:You're|You are) (?:very |most )?welcome(?:, [A-Z]\w+)?|My pleasure|No problem": "कोई बात नहीं।",
    r"(?:I understand|I see|Of course|Sure|Certainly|Okay|All right|Got it)(?:,? [A-Z]\w+)?": "जी।",
    r"(?:Hi|Hello)(?: there)?(?:, [A-Z]\w+)?": "नमस्ते।",
    r"(?:(?:And )?Is there|Do you need|Can I help with) (?:anything|something) else\b.*\?|(?:How|What else) (?:can|may) I (?:help|do)\b.*\?|What (?:can|may) I (?:help|do)\b.*\?": "बताइए, और क्या मदद चाहिए?",
    r"(?:(?:Would|Do) you (?:like|want)|Should|Shall|Can|May|Could)\b[^?]*\b(?:colleague|person|someone|human|member of staff)\b[^?]*\?": _PERSON_Q,
    r"(?:Would you like|Do you want|Shall I|Should I)\b[^?]*\brefund\b[^?]*\?": "क्या आपको रिफंड चाहिए?",
    r"(?:Could|Can|Would) you\b[^?]*\b(?:order (?:number|id)|number|id)\b[^?]*\b(?:bought|purchased|ordered|order was|item|product)\b[^?]*\?": "नंबर दोबारा बताइए, या यह बताइए कि आपने क्या ख़रीदा था।",
    r"(?:(?:Could|Can|Would) you\b[^?]*|What(?:'s| is) (?:the|your) )\b(?:order (?:number|id)|number|id)\b[^?]*\?|(?:Please )?(?:tell|give) me the order (?:number|id)": "ऑर्डर नंबर क्या है?",
    r"(?:Which|What) (?:order|item|one|product)\b[^?]*\?|(?:Could|Can) you\b[^?]*\bwhich (?:order|item|one|product)\b[^?]*\?": "यह किस ऑर्डर के बारे में है?",
    r"(?:Could|Can|Would) you\b[^?]*\b(?:repeat|say (?:that|it) again|clarify|rephrase|explain)\b[^?]*\?|(?:Sorry, )?I didn't (?:catch|understand|get) (?:that|it)": "ठीक से समझ नहीं आया। फिर से बताइए।",
    r"(?:I'm sorry, (?:but )?|Sorry, (?:but )?|Unfortunately, )?I (?:don't|do not|can't|cannot) (?:have|see|find|provide|give|access)\b(?:[^?]*\b(?:information|info|details?|data|record|answer|access)\b)[^?]*": "यह जानकारी मेरे पास नहीं है।",
    r"(?:I'm sorry, (?:but )?|Sorry, (?:but )?|Unfortunately, )?I (?:don't|do not) have any way to\b[^?]*|(?:I'm sorry, (?:but )?|Sorry, (?:but )?)?I (?:can't|cannot|am not able to|'m not able to) (?:do|help with|change|arrange|process|cancel|send|answer) (?:that|this|it)\b[^?]*": "यह मुझसे नहीं हो पाएगा।",
}.items())
_TALK_RE = [(re.compile(rf"(?:{p})[.!]?", re.I), h) for p, h in _TALK]
FIXED = tuple(dict.fromkeys([*REFUND.values(), *(h for _, h in _TALK if "{" not in h)]))             # the same in every call
_SORRY = re.compile(r"^(?:I'm|I am) (?:very |so )?sorry,? (?:but )?", re.I)
_SAME = str.maketrans({"\u2019": "'", "\u2018": "'", "\u00a0": " ", "\u202f": " ", "\u2011": "-"})


@dataclass(frozen=True)
class Said:
    text: str
    claims: list[Claim] = field(default_factory=list)


class _Line:
    """Hindi text that grows, and remembers which words stand for which fact."""

    def __init__(self) -> None:
        self.text, self.claims = "", []                          # type: str, list[Claim]

    def add(self, piece: str, *claims: Claim | None) -> None:
        at = len(self.text)
        self.text += piece
        self.claims += [Claim(c.kind, at, at + len(piece.rstrip(" ।")), c.support, c.fact_id) for c in claims if c]

    def sentence(self) -> None:
        if self.text and not self.text.endswith(" "):
            self.text += " "


GREET = "नमस्ते, मैं {name} हूँ, {business} की तरफ़ से एक ऑटोमेटेड असिस्टेंट। बताइए, क्या मदद चाहिए?"


class Hindi:
    """``known``: the owner's own sentences, English to Hindi."""

    def __init__(self, known: Mapping[str, str] | None = None) -> None:
        self._known = {_plain(k): v for k, v in (known or {}).items()}

    spoken = staticmethod(spoken)

    @staticmethod
    def advice(clause: str) -> str:
        if re.search("[\u0900-\u097f]", clause):
            return f'You wrote "{clause}" in Hindi. Nobody heard it. Write the same in English: the phone system says it in Hindi.'
        return ""

    def say(self, text: str, claims: list[Claim], evidence: EvidenceSet) -> Said | None:
        """The same in Hindi, or None when there are no words for it here."""
        text = text.translate(_SAME).strip()
        if re.search("[\u0900-\u097f]", text):
            return Said(text)                                        # the owner's greeting is Hindi already
        line = _Line()
        if (own := self._known.get(_plain(text))) is not None:
            line.add(own, *claims)
            return Said(line.text.strip(), line.claims)
        if talk := _talk(text):
            return Said(talk)
        at, asked = 0, False
        for part in re.split(r"(?<=[.?!])\s+|(?<=;)\s*", text):
            at = text.index(part, at)
            mine = [c for c in claims if at <= c.start < at + len(part)]
            line.sentence()
            if mine:
                if not (_question(part, mine, evidence, line) if part.endswith("?") else _facts(part, text, mine, evidence, line)):
                    return None
            elif talk := _talk(part.rstrip(";")[:1].upper() + part.rstrip(";")[1:]):
                line.add(talk)
            elif part.endswith("?") or not claims:
                return None                                          # a question must not get lost, and a remark may be all there is
            at += len(part)
        return Said(line.text.strip(), line.claims) if line.text.strip() else None


def _plain(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", text.translate(_SAME).lower()))


def _talk(text: str) -> str:
    for pattern, hindi in _TALK_RE:
        if m := pattern.fullmatch(text):
            return hindi.format(**m.groupdict())
    if (rest := _SORRY.sub("", text)) != text:
        return _talk(rest[:1].upper() + rest[1:])
    return ""


def _value(ev: EvidenceSet, subject: str, name: str) -> Any:
    return next((f.value for f in ev.trusted({subject}) if f.field == name), None)


def _question(part: str, claims: list[Claim], ev: EvidenceSet, line: _Line) -> bool:
    """"Do you mean the kettle or the lamp?" and "Would you like a refund for the lamp?"."""
    by_id = {f.id: f for f in ev.trusted()}
    if any(c.kind not in ("item", "order") or c.fact_id not in by_id for c in claims):
        return False
    subjects = list(dict.fromkeys(by_id[c.fact_id].subject for c in claims if c.fact_id))
    items = [str(_value(ev, s, "item") or s.removeprefix("order:")) for s in subjects]
    if re.search(r"\brefund\b", part, re.I):
        line.add(f"क्या आपको {items[0]} वाले ऑर्डर का रिफंड चाहिए?" if len(items) == 1 else "क्या आपको रिफंड चाहिए?")
    elif re.search(r"\b(?:mean|one|which|about|talking|asking|referring)\b|\bor\b|\bis (?:it|that|this)\b", part, re.I):
        line.add(f"क्या यह {items[0]} वाले ऑर्डर के बारे में है?" if len(items) == 1 else "यह किस ऑर्डर के बारे में है: " + " या ".join(f"{i} वाला" for i in items) + "?")
    else:
        return False
    return True


_STATUS = {"delivered": "डिलीवर हो चुका है", "in_transit": "रास्ते में है", "shipped": "रास्ते में है", "processing": "अभी तैयार हो रहा है", "cancelled": "कैंसल हो चुका है"}
_PAY = {"captured": "पेमेंट हो गया है", "succeeded": "पेमेंट हो गया है", "failed": "पेमेंट नहीं हो पाया", "declined": "पेमेंट नहीं हो पाया", "pending": "पेमेंट अभी पूरा नहीं हुआ है"}
_FLAG = {"unpaid": "ऑर्डर में अभी भी अनपेड दिख रहा है", "paid": "ऑर्डर में पेड दिख रहा है"}
_JOIN = {"payment": " वाले ऑर्डर का ", "total": " वाले ऑर्डर की ", "order_payment_flag": " वाले ऑर्डर में ", "return_window": " वाले ऑर्डर में ", "return_window_days": " वाले ऑर्डर में "}
_WINDOW = {"closed": "रिटर्न का समय निकल चुका है", "open": "रिटर्न का समय अभी बाकी है"}


def _facts(part: str, text: str, claims: list[Claim], ev: EvidenceSet, line: _Line) -> bool:
    by_id = {f.id: f for f in ev.trusted()}
    groups: dict[str, dict[str, tuple[Claim, Fact]]] = {}
    for c in claims:
        if c.kind == "absent":
            line.sentence()
            line.add(f"आपके नाम पर ऑर्डर {text[c.start:c.end].upper()} नहीं मिल रहा।", c)
        elif (f := by_id.get(c.fact_id or "")) is None:
            return False
        else:
            groups.setdefault(f.subject, {}).setdefault(f.field, (c, f))
    for subject, facts in groups.items():
        line.sentence()
        if not _about(subject, facts, ev, line):
            return False
    return bool(line.text.strip())


def _about(subject: str, facts: dict[str, tuple[Claim, Fact]], ev: EvidenceSet, line: _Line) -> bool:
    def claim(*names: str) -> Claim | None:
        return next((facts[n][0] for n in names if n in facts), None)

    left = set(facts)
    sentences: list[list[tuple[str, tuple[Claim | None, ...]]]] = []
    status = _value(ev, subject, "status")
    if left & {"status", "delivered_on", "arrives_on"}:
        day = (facts.get("delivered_on") or facts.get("arrives_on") or (None, None))[1]
        if "delivered_on" in facts and day:
            sentences.append([(f"{_day(str(day.value))} को डिलीवर हो गया था", (claim("delivered_on"), claim("status")))])
        elif str(status) in _STATUS:
            s: list[tuple[str, tuple[Claim | None, ...]]] = [(_STATUS[str(status)], (claim("status", "arrives_on"),))]
            if day:
                s += [(" और ", ()), (f"{_day(str(day.value))} तक पहुँच जाना चाहिए", (claim("arrives_on"),))]
            sentences.append(s)
        else:
            return False
        left -= {"status", "delivered_on", "arrives_on"}
    whole = bool(sentences)                                          # the first sentence wants the order as its subject
    if "payment" in left or "order_payment_flag" in left:
        s = []
        if "payment" in facts:
            if str(facts["payment"][1].value) not in _PAY:
                return False
            s.append((_PAY[str(facts["payment"][1].value)], (claim("payment"),)))
        if "order_payment_flag" in facts:
            flag = str(facts["order_payment_flag"][1].value)
            s += ([(", लेकिन " if flag == "unpaid" else " और ", ())] if s else []) + [(_FLAG[flag], (claim("order_payment_flag"),))]
        sentences.append(s)
        left -= {"payment", "order_payment_flag"}
    if "total" in left:
        sentences.append([("क़ीमत ", ()), (_money(facts["total"][1].value, str(_value(ev, subject, "currency") or "USD")), (claim("total"),)), (" है", ())])
        left.discard("total")
    if "refund" in left:
        state = str(facts["refund"][1].value)
        if state == "refused" and _value(ev, subject, "return_window") == "closed":
            state = "too late"
            left.discard("return_window")                            # the reason is part of that sentence
        sentences.append([(REFUND[state].rstrip("।"), (claim("refund"),))])
        left.discard("refund")
    if "return_window" in left:
        sentences.append([(_WINDOW[str(facts["return_window"][1].value)], (claim("return_window"),))])
        left.discard("return_window")
    if "return_window_days" in left:
        sentences.append([("रिटर्न के लिए ", ()), (f"{facts['return_window_days'][1].value} दिन", (claim("return_window_days"),)), (" मिलते हैं", ())])
        left.discard("return_window_days")
    if left - {"item", "order_id"}:
        return False                                                 # a fact that there is no Hindi for yet
    named = [c for c in (claim("item"), claim("order_id")) if c]
    lead = next((f for f in ("payment", "order_payment_flag", "total", "refund", "return_window", "return_window_days") if f in facts), "")
    item_first = bool(named) and "item" in facts and "order_id" not in facts and not whole
    if named:
        item, number = facts.get("item"), facts.get("order_id")
        if item:
            line.add(str(item[1].value), item[0])
            line.add(" वाला ऑर्डर" if whole or number or not sentences else _JOIN.get(lead, " वाला ऑर्डर: "))
        else:
            line.add("ऑर्डर")
        if number:
            line.add(" ")
            line.add(str(number[1].value), number[0])
            line.add("" if whole or not sentences else ": ")
        if whole:
            line.add(" ")
        elif not sentences:
            line.add(" है।")
    elif whole:
        line.add("यह ऑर्डर ")
    if item_first and lead == "order_payment_flag":                  # "वाले ऑर्डर में" has just been said
        sentences[0][0] = (sentences[0][0][0].removeprefix("ऑर्डर में "), sentences[0][0][1])
    for i, s in enumerate(sentences):
        if i:
            line.add(" ")
        for piece, by in s:
            line.add(piece, *by)
        line.add("।")
    return True
