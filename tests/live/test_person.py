"""When a colleague is called, and when one is only offered."""
import pytest

from src.live.call import agreed, wants_person

OFFERED = "I'm sorry, I don't have that information. Would you like me to connect you with a colleague?"


@pytest.mark.parametrize("text,before,yes", [
    ("Yes, please, a colleague.", OFFERED, True), ("Okay.", OFFERED, True), ("Sure, go ahead.", "I can't answer that myself. Should a colleague help you?", True),
    ("No, thanks.", OFFERED, False), ("Yes.", "Is it order A81?", False),
    ("Yes, please.", "Should I ask a colleague to approve your refund?", False),                # that yes is about money, and the refund has its own way
    ("Yes, but first tell me where my lamp is and why it is so late.", OFFERED, False),          # there is more to answer
    ("Yes.", "A colleague can help. Is it about the lamp?", False),
])
def test_a_plain_yes_to_an_offered_colleague(text, before, yes):
    assert agreed(text, before) is yes


def test_asking_for_a_person_counts_without_an_offer():
    assert wants_person("Can I talk to a real person, please?", "How can I help?")
