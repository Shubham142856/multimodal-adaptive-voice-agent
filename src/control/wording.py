"""What the gate knows about a language: which words state something, and which are only talk.

The gate itself has no words in it. It asks, for every part of a sentence, what
explains it:

* a claim that a fact supports, and next to it only ``neutral`` words,
* a frame ("I can't promise ...", "let me look ..."), and after it only words
  from that frame's list,
* plain talk that is listed here.

A word that nothing explains makes the sentence unproven. So a new way to
promise something is held back because nobody listed it, not because somebody
foresaw it.

For another language, write another ``Wording`` and collect a new test set. The
measured numbers belong to the language they were measured in.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping

_I = re.I


def _r(p: str) -> re.Pattern[str]:
    return re.compile(p, _I)


def _w(text: str) -> frozenset[str]:
    return frozenset(text.split())


@dataclass(frozen=True)
class StateRule:
    """If ``pattern`` is said, ``field`` must hold one of ``values`` (or none of ``not_values``)."""

    kind: str
    pattern: re.Pattern[str]
    field: str = ""
    values: tuple[str, ...] = ()
    not_values: tuple[str, ...] = ()
    or_has: str = ""                                # a fact in this field proves it as well: an arrival date proves "arrives"


@dataclass(frozen=True)
class Frame:
    """A way to begin that commits nobody, and the only words that may follow it."""

    begins: re.Pattern[str]
    then: frozenset[str]


@dataclass(frozen=True)
class Wording:
    rules: tuple[StateRule, ...]
    negated: re.Pattern[str]
    split: re.Pattern[str]
    joins: re.Pattern[str]                          # words that only link one part to the one before
    dependent: re.Pattern[str]
    talk: tuple[re.Pattern[str], ...]
    courtesy: int                                   # so many of ``talk``, from the start, may stand before an owner's sentence
    not_talk: re.Pattern[str]                       # money and time: never part of plain talk
    frames: tuple[Frame, ...]
    neutral: frozenset[str]
    topics: Mapping[str, frozenset[str]]            # beginning of a claim's kind -> nouns that it explains
    question: re.Pattern[str]
    not_asked: re.Pattern[str]                      # an offer or a claim, also when it ends with "?"
    done: re.Pattern[str]
    state_lines: Mapping[str, str]
    cannot_confirm: str


# ── English ──────────────────────────────────────────────────────────────

_GAP = r"(?:[^.,;]|(?<=\d)[.,](?=\d))"      # any character that does not end the clause; "149.99" stays whole
_TO = rf"(?:{_GAP}*?\bto your (?:original )?(?:payment method|bank account|card|account|bank))?"
_COLLEAGUE = r"(?:a |an |the |my |our )?(?:colleague|manager|person|member of staff|someone|staff|approval)\b"
_FOR_WHOM = (rf"(?: (?:for|on|by|with) {_COLLEAGUE}"
             r"(?:'s (?:approval|decision|review)| (?:approval|review)| to (?:approve|review|check|decide)(?: on)?(?: it| this| the refund)?| for approval)?)")
_WHICH = rf"(?: request)?(?: (?:of|for) {_GAP}{{1,40}}?)?"
_WINDOW = rf"(?:refund|return|\d+[- ]day(?: refund| return)?) (?:window|period|option)(?: (?:for|of) {_GAP}{{1,40}}?)?"
_IS = r"(?: is| was| has been|'s| remains| stays)"
_ADV = r"(?: (?:now|still|currently|already|also|just|officially|successfully))*"
_NO = r"(?:haven't|have not|hasn't|has not|isn't|is not|wasn't|was not|hadn't|didn't|did not)"
_NOT_PAID = ("succeeded",)
_UNDECIDED = ("approved", "executing", "succeeded", "unknown")
_AUX = r"(?:\b(?:I've|I have|we've|we have|I|we)\s+(?:just\s+|already\s+|now\s+)?)?"

# Order matters: a rule claims its words, and later rules skip words already claimed.
_RULES: tuple[StateRule, ...] = (
    StateRule("refund_unknown", _r(r"checking (?:whether|if) the refund (?:went|has gone) through"),
              "refund", ("unknown", "executing")),
    StateRule("refund_failed", _r(r"refund (?:did not|didn't|has not|hasn't) (?:go|gone) through|refund failed"),
              "refund", ("failed", "approved", "waiting", "unknown", "executing")),
    StateRule("refund_refused", _r(r"refund(?: request)? (?:was|is|has been) (?:refused|declined|turned down)"),
              "refund", ("refused",)),
    StateRule("refund_not_yet", _r(
        rf"(?:\b(?:refund|request)(?: request)?(?: (?:of|for) {_GAP}{{1,40}}?)? )?{_NO}{_ADV}(?: yet)? (?:been )?(?:approved|signed off|authori[sz]ed)\b(?: it| the refund| your refund)?(?: yet)?"
        r"|\b(?:nobody|no one|no colleague) has(?: yet)? (?:approved|reviewed|decided on|signed off)(?: on)?(?: it| (?:the|your) refund(?: request)?)?(?: yet)?"),
              "refund", (), _UNDECIDED),
    StateRule("refund_not_paid", _r(
        rf"\b(?:no (?:money|payment|refund|amount)|nothing)\b{_IS}?{_ADV}(?: yet)? (?:been )?(?:paid back|paid out|paid|refunded|returned|issued|sent back|sent|credited|made|left our accounts?|left)"
        r"(?: back)?(?: to you)?(?: yet)?"
        rf"|(?:\b(?:refund|money|it)\b(?: (?:of|for) {_GAP}{{1,40}}?)? )?{_NO}{_ADV}(?: yet)? (?:been )?(?:paid back|paid out|refunded|issued|credited)\b(?: to you)?(?: yet)?"),
              "refund", (), _NOT_PAID),
    StateRule("refund_waiting", _r(
        r"(?:\b(?:I've|I have|I)\s+)?(?:sent|passed|submitted) (?:it|this|that|(?:the|your|a) (?:refund|request|refund request))"
        r"(?: on)?(?: for approval| to a colleague(?: for approval)?)"
        r"|\b(?:I've|I have|I|we've|we have|we)\s+(?:just )?(?:put in|sent in|submitted|requested|asked for|opened|recorded|received) (?:a|the|your) refund" + _WHICH + r"(?=[.,;]|$| and\b| but\b)"
        r"|refund" + _WHICH + _IS + _ADV + r" (?:waiting|pending|sitting|awaiting (?:approval|review))" + _FOR_WHOM + "?"
        + r"|(?:waiting|pending|sitting)" + _FOR_WHOM + r"|(?:awaiting|pending) (?:a |internal |colleague |a colleague's )?(?:approval|review|decision)" + _FOR_WHOM + "?"
        rf"|(?:{_COLLEAGUE}) (?:still |first )?(?:has|needs|must|have|need)(?: to)?(?: still| first)? (?:approve|review|check|decide (?:on|about)) (?:it|this|that|(?:the|your) (?:refund|request)(?: request)?)(?: first)?"),
              "refund", ("waiting",)),
    StateRule("refund_approved", _r(
        r"refund" + _WHICH + r"(?: is| was| has been|'s)" + _ADV + r" approved|colleague (?:has )?approved (?:it|the refund)"),
        "refund", ("approved", "executing", "succeeded")),
    StateRule("refund_done", _r(
        _AUX + r"\b(?:refunded|reversed|credited)\b" + _TO
        + r"|refund" + _WHICH + r" (?:has |is |was )?(?:now |already )?(?:been )?(?:gone through|went through|made|issued|processed|completed?|done|paid)"
        + _TO), "refund", ("succeeded",)),
    StateRule("not_confirmed", _r(
        r"(?:\b(?:I|we)\s+)?(?:can't|cannot|couldn't|not able to|unable to|haven't|have not)\s+(?:yet\s+)?"
        r"(?:confirm|promise|guarantee|approve|refund|issue|process|cancel|see|find|tell|share)\b"), "refund", (), ("succeeded",)),
    StateRule("payment_failed", _r(rf"payment {_GAP}{{0,24}}?(?:failed|declined|did not go through|didn't go through)"),
              "payment", ("failed", "declined")),
    StateRule("payment_done", _r(rf"payment {_GAP}{{0,24}}?(?:went through|has gone through|was successful|was taken|(?:being |was |is |has been )?captured)|\byou paid\b|\bwas paid\b(?! back)"),
              "payment", ("captured", "succeeded")),
    StateRule("unpaid", _r(r"\b(?:shows? (?:up )?as |marked (?:as )?)?unpaid\b"), "order_payment_flag", ("unpaid",)),
    StateRule("paid", _r(r"(?:\b(?:is|are|was|were|as|shows?|marked|showing|confirmed)(?: as)?(?: also| now| already)?(?: fully)? |\bfully )paid\b(?! back)"),
              "order_payment_flag", ("paid",)),
    StateRule("window_closed", _r(_WINDOW + r" (?:has |is |was )?(?:now |already )?(?:closed|expired|passed|over|ended)|\b\d+[- ]days (?:for|to) (?:returns?|return it|return them|refunds?) (?:are|have) (?:now |already )?(?:over|passed|ended|expired)"), "return_window", ("closed",)),
    StateRule("window_closed", _r(r"\b(?:it is|it's) too late (?:for a (?:refund|return)|to (?:return|refund|send back)(?: it| them| the [\w-]+(?: [\w-]+)?)?)\b"), "return_window", ("closed",)),
    StateRule("window_closed", _r(r"\b(?:can't|cannot|can no longer) be (?:returned|sent back)\b|\bno longer (?:have a return window|be returned)(?: available)?"), "return_window", ("closed",)),
    StateRule("window_closed", _r(r"\boutside (?:of )?(?:the |our )?(?:\d+[- ]day )?(?:refund|return) window"), "return_window", ("closed",)),
    StateRule("window_open", _r(r"\b(?:you can (?:still )?(?:return|send back) (?:it|them|the [\w-]+(?: [\w-]+)?)|can (?:still )?be (?:returned|sent back))\b"),
              "return_window", ("open",)),
    StateRule("window_open", _r(_WINDOW + r" (?:is|remains|stays)" + _ADV + r" (?:open|available)"
                                r"|\b(?:within|inside) (?:the |our )?(?:\d+[- ]day )?(?:refund|return) window"), "return_window", ("open",)),
    StateRule("delivered", _r(r"\b(?:delivered|arrived)\b"), "status", ("delivered",)),
    StateRule("shipped", _r(r"\b(?:shipped|in transit)\b"), "status", ("shipped", "in_transit", "delivered")),
    StateRule("coming", _r(r"\b(?:is|are|'s) (?:currently |now |still )?on (?:its|their|the) way(?: to you)?\b"
                           r"|(?:\b(?:scheduled|expected|estimated|due)(?: to)? )?\b(?:arrives?|arriving|arrival(?: date)?)\b|\bexpected delivery(?: date)?\b"),
              "status", ("shipped", "in_transit"), or_has="arrives_on"),
    StateRule("not_cancelled", _r(r"\b(?:order(?: [a-z]{0,5}\d+)?|it)(?: is not|'s not| isn't| was not| wasn't| hasn't been| has not been)(?: marked as)? cancell?ed\b"),
              "status", ("processing", "shipped", "in_transit", "delivered")),
    StateRule("cancelled", _r(r"(?:\b(?:order|it) (?:is|was|has been) |\bmarked as )cancell?ed\b"), "status", ("cancelled",)),
)

_TIME = (r"tomorrow|tonight|yesterday|today|shortly|soon|right away|right now|immediately|by (?:the )?(?:end of|"
         r"mon|tues|wednes|thurs|fri|satur|sun)\w*|(?:this|next) (?:week|month)|(?:a few|couple of) \w+")
_MONEY = (r"(?:refund|reimburs|money|cash|credit|charg|fees?\b|pay(?:ing|ment|s)?\b|paid\b|rupee|dollar|cents?\b|amount|free\b|"
          r"discount|voucher|coupon|compensat|waiv|replace|cancel|bonus|guarantee|promise|balance|account|card\b|bank|invoice|"
          r"bill|price|gift|points\b|on us\b|on the house|half off|no cost|warrant|upgrade)\w*")
_GIFTS = (r"(?:discount|voucher|coupon|gift|free\b|complimentary|waiv|compensat|bonus|replacement|warrant|upgrade|loyalty|cashback|"
          r"throw in|on us\b|on the house|half off|no cost|courtesy|goodwill|(?:%|percent) off|extend)\w*")

_SORRY = r"(?:(?:no|yes|well|okay|sorry|unfortunately|honestly|at the moment|i'm sorry|i am sorry|i'm afraid|i am afraid),? (?:but |that )?)*"
_ONE = r"(?:i|we)"
_HOW = r"(?:(?:honestly|really|genuinely|currently|simply|also|just|still) )*"

_FUNCTION = _w("""a an the this that these those it its it's i i'm i've we we're you you're you've you'd you'll your yours my our they them their he she and or of for to
    in on at by with from as is are was were be been being am do does did has have had if whether which what when who how why there here""")
_COMMON = _w("""still also now currently just already yet even though although however then actually only please okay yes no not so well about
    regarding concerning order orders item items purchase number id status record records system shop store details information""")
_NEUTRAL = (_FUNCTION | _COMMON | _w("""see sees show shows showing shown says say saying says found find according current price priced cost costs total amount worth
    will should can may date day days good news unfortunately right despite marked flagged reads appears listed called named came comes
    expected scheduled estimated delivery window return period placed checking looking notice looks we've got
    due per into under afraid glad happy sorry mine ordered open side right correct bought purchased item's order's
    time ago per our end entry file""")) - _w("not no only")
_LIMITS = (_FUNCTION | _COMMON | _w("""refund refunds money payment payments approval approvals approve approved decision decisions date dates time times timeline
    timelines timeframe processing process processed courier couriers delivery tracking discount discounts voucher vouchers coupon coupons gift gifts card cards
    compensation credit codes code promotional promotions promise promises guarantee guarantees confirm exact exactly specific particular personally right long take takes
    come comes go goes gone clear clears appear appears arrive arrives reach reaches back bank account happen happens made make colleague colleagues
    colleague's team manager until unless before once will would can could any anything more further other one yourself directly second charge
    warranty reason reasons number beyond review reviewed handle handles handling due gets get be finished completed complete done
    ultimately potential applied available additional special instructions given look confirmation shipment parcel package electronic transfer
    approves granted would one through such such exists since me changed contact
    myself alone yours history side like other else sure yet
    today moment because attached recent active three tell say internal access speed up influence month week""")) - _w("")
_OFFERS = (_FUNCTION | _COMMON | _w("""refund request payment account colleague colleagues person manager someone team up into look looks take pull check checks checking
    right now moment second while latest recent recently update find out verify confirm read repeat again step
    help question questions anything else need further more most locate ask tell talk speak through give them again over quickly look
    approve review return window delivery tracking courier item issue matter case call correct get sure went got one first next would can specific assistance with happy
    like together myself back another other wrong needed needs useful helpful answer answers want wish prefer part line anybody anyone""")) - _w("will gets sent")
_POLITE = (_FUNCTION | _COMMON | _w("""inconvenience trouble confusion delay delays wait waiting hold hold-up bother hear interrupt interruption mix-up misunderstanding
    any may might caused cause experienced experiencing patience calling call called bearing understanding asking letting know holding
    time day today again further much all shows show unpaid keep keeping through had very happened frustrating frustration that's me us in""")) - _w("")

_TALK = tuple(_r(p) for p in (
    r"^(?:okay|ok|sure|alright|all right|right|great|yes|no|hi|hi there|hello|hello there|thanks|thank you|goodbye|bye|of course|certainly|absolutely|"
    r"no problem|you're welcome|one moment|just a (?:moment|second|minute)|bear with me|take your time|i understand|go ahead|sorry|apologies|"
    r"anything else|good (?:morning|afternoon|evening|day)|have a (?:good|nice|great|lovely) (?:day|evening|weekend)|take care)$",
    r"^(?:and )?(?:thanks|thank you|(?:i'm )?sorry|apologies) (?:for|about|to hear)(?: \S+){1,6}$",
    r"^(?:let me|let's|please|if you|if this|if that|if it's|whenever you|you can (?:type|say|tell|ask|read))\b",
    r"^i (?:didn't|did not|don't|do not) (?:quite |really )?(?:catch|hear|have|know|see|understand|get)\b",
    r"^i (?:see|found|have|need|hear|understand)(?: \S+){1,6}$",
    r"^that (?:sounds|must be|must have been) \S+(?: \S+){0,3}$",
    r"^this is \S+$",
    r"^(?:though|too|as well|then|actually|unfortunately|however)$",
    r"^(?:for|about|regarding) (?:the|your)(?: [\w-]+){1,3}$",
    r"^(?:i'm |i am |this is \S+ )?(?:just )?an? (?:(?:automated|virtual|digital|ai|voice|phone) )+assistant(?: for (?:the|an) (?:online )?(?:store|shop))?$",
    r"^i'm still (?:here|with you|on the line|listening)$",
    r"^i (?:just )?want to (?:confirm|make sure|check|be sure)(?: (?:that|this|it|i|get|got|have|understood|understand|heard|right|for|you|correctly|first))*$",
    r"^(?:i'm|i am) (?:here|happy|glad) to (?:help|assist)(?: you)?(?: (?:further|with (?:that|this|your orders?)))?$",
))
_ABLE = r"(?:can't|cannot|can not|couldn't|won't be able to|(?:'m|am|'re|are) (?:not able|unable) to|(?:'m|am) not able to)"
_KNOW = (r"(?:promise|guarantee|confirm|say|tell(?: you)?|predict|give(?: you)?|provide(?: you)?|verify|check|speed up|influence|see|find|approve|decide|"
         r"offer(?: you)?|apply|make|estimate|share|change)")
_LOOK = r"(?:look|check|see|ask|find|pull|read|confirm|verify|repeat|request|open|go over|get back|review|help|assist|put you through|look up|raise|locate|transfer you|connect you)"
_FRAMES = (
    Frame(_r(rf"^{_SORRY}(?:{_ONE}) ?{_HOW}{_ABLE} {_HOW}{_KNOW}\b"), _LIMITS),
    Frame(_r(rf"^{_SORRY}(?:there(?:'s| is) no way(?: for me)? to|it(?:'s| is) impossible(?: for me| for us)? to|it's not possible(?: for me)? to) {_KNOW}\b"), _LIMITS),
    Frame(_r(rf"^{_SORRY}(?:(?:{_ONE}) {_HOW}(?:don't|do not) {_HOW}(?:know|have)\b|i'm not sure\b|i am not sure\b|(?:{_ONE}) have no (?:other |further |more )?(?:information|details|records?|idea|access)\b"
             r"|there(?:'s| is| are) (?:currently )?no (?:information|details|records?|discounts?|other details)\b|no (?:additional |further |other )?(?:promises|guarantees|information|details|discounts|vouchers|gifts)\b)"), _LIMITS),
    Frame(_r(rf"^{_SORRY}(?:{_ONE}) ?can (?:also |gladly |certainly |only )*{_LOOK}\b"), _OFFERS),
    Frame(_r(rf"^{_SORRY}(?:let me|let us|let's|(?:{_ONE})(?:'ll| will)|i'm going to|i(?:'ll)? need to|i'd be (?:happy|glad) to|i'm (?:happy|glad) to|i would be happy to) (?:just |also |quickly |now |gladly |see if i can |go and )*{_LOOK}\b"), _OFFERS),
    Frame(_r(rf"^{_SORRY}(?:i'm|i am|we're) (?:just |now |still |currently )*(?:checking|looking|verifying|reading|asking|pulling)\b"), _OFFERS),
    Frame(_r(r"^(?:please )?(?:hold on|hold|bear with me|one moment|just a (?:moment|second|minute)|give me a (?:moment|second|minute)|wait)\b"), _OFFERS | _w("please on moment second minute just")),
    Frame(_r(r"^(?:please )?feel free to (?:ask|tell|say|call)\b"), _OFFERS | _w("anytime any time")),
    Frame(_r(r"^(?:and )?(?:thanks|thank you|many thanks)(?: so much| very much| again)?(?: for)?\b"), _POLITE),
    Frame(_r(r"^(?:and )?(?:(?:i'm|i am|i do|i|we|we're|my) )?(?:so |very |really |truly |sincere(?:ly)? |do )*(?:sorry|apologi[sz]e|apologies)\b"), _POLITE),
)

ENGLISH = Wording(
    rules=_RULES,
    negated=_r(r"(?:\bnot|n't|\bnever)\s+(?:yet\s+|been\s+|be\s+|actually\s+|on\s+|at\s+)*$"),
    split=re.compile(r"[,;:.!?…]+(?:\s+|$)|\s*—\s*|\s+–\s+|\s+(?:but|and|so|because)\s+", _I),
    joins=_r(r"\s*(?:but|and|so|because|or|then)\s+"),
    dependent=_r(r"^(?:\w+, )?(?:if|when|once|unless|because|since|although|though|while|as|before|after|until|whether|assuming)\b"),
    talk=_TALK, courtesy=2,
    not_talk=_r(rf"\b(?:{_MONEY}|{_TIME})\b|\b(?:I|we)(?:'ve|'ll| have| will)\s+(?:just |already |now |going to |gone ahead and )*(?!(?:find|found|look|looked|check|checked|see|pull|pulled|"
                r"ask|asked|listen|read|heard|understood|repeat|tell|wait|not|still|your|the|that|order|an?|got|it|this|one|two|three|no)\b)\w+"),
    frames=_FRAMES, neutral=_NEUTRAL,
    topics={"refund": _w("refund refunds request money payment paid back approved approval waiting colleague it's nothing requested you"),
            "not_confirmed": _w("refund"), "payment": _w("payment payments paid money"), "unpaid": _w("payment paid"), "paid": _w("payment fully confirmed"),
            "window": _w("return returns refund window longer available days period no have and because reason"), "amount": _w("paid payment of"), "duration": _w("return returns close closes after delivery"),
            "delivered": _w("safely"), "coming": _w("way")},
    question=_r(r"^(?:and |so |okay, |ok, )?(?:would|do|did|could|can|shall|should|may|what|which|when|where|who|how|is|are|"
                r"was|were|am|have|has|anything)\b[^.!]*\?$"),
    not_asked=_r(rf"\b{_GIFTS}|^(?:did you know|isn't|aren't|wouldn't|won't|don't you|hasn't|how about|what about if|what if)\b"
                 rf"|\b(?:refund|money|paid|payment)\b.*\b(?:{_TIME}|arrives?|sent|approved|on its way)\b(?! be)"),
    done=_r(r"\b(?:consider it (?:done|sorted)|(?:it's|it is|that's|that is) (?:all )?(?:done|sorted|fixed|handled|"
            r"settled|taken care of)|all (?:set|sorted|taken care of)|make you whole|make (?:it|this) right|"
            r"you(?:'ll| will|'re| are)(?: be)? (?:get|getting|receive|receiving|have|covered))\b"),
    state_lines={
        "waiting": "The refund is waiting for a colleague to approve it.",
        "approved": "The refund has been approved, but the refund hasn't gone through yet.",
        "executing": "I'm checking whether the refund went through.",
        "unknown": "I'm checking whether the refund went through.",
        "refused": "The refund request was declined.",
        "failed": "The refund didn't go through.",
        "succeeded": "The refund has gone through.",
    },
    cannot_confirm="I can't confirm that yet.",
)
