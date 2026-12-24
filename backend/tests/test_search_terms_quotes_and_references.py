"""A quoted phrase in any quotes and a reference such as a pass or plate number are searched for (lx-showcase; fail
on the code before: Chat was asked "Who could have used visitor pass V-0388, and who passed the message 'the side
one works'?" and searched for eight long ordinary words instead, so the pass log row and the three relayed messages
that say exactly those things were never found)."""
from services.phone import chat_retrieval as C

ASKED = ("What happened at Brightwater on the evening of 16 May 2024, the evening before the fourth theft night? Who "
         "could have used visitor pass V-0388, and who passed the message 'the side one works'?")


def test_the_quoted_message_and_the_pass_number_come_first():
    found = C.terms(ASKED)
    assert found[:2] == ["the side one works", "v 0388"]
    assert len(found) == 8


def test_phrases_in_single_curly_and_double_quotes_are_phrases():
    assert C.terms("what did 'the side one works' mean")[0] == "the side one works"
    assert C.terms("what did ‘the side one works’ mean")[0] == "the side one works"
    assert C.terms("what did “the side one works” mean")[0] == "the side one works"
    assert C.terms('what did "the side one works" mean')[0] == "the side one works"


def test_an_apostrophe_inside_a_word_opens_no_phrase():
    assert C.terms("Did Kell's phone message Marsh's on 4th May?") == ["marsh", "kell", "4th", "may"]


def test_references_of_letters_and_digits_are_kept_before_words():
    assert C.terms("plate 1HN-2919 and invoice INV1187") == ["1hn 2919", "inv1187", "invoice", "plate"]


def test_phone_numbers_and_ordinals_are_unchanged():
    assert C.terms('text "meet at the dock" to +1 202-555-0143') == ["meet at the dock", "202 555 0143"]
    assert "4th" in C.terms("the 4th theft")


def test_the_document_word_search_takes_the_quoted_message_and_the_pass_number_first():
    from services.meaning_search import search_terms
    searched, not_searched = search_terms(ASKED)
    assert searched[:2] == ["the side one works", "V-0388"]
    assert "V-0388" not in not_searched and len(searched) == 8


def test_the_document_word_search_is_unchanged_for_a_question_without_quotes_or_references():
    from services.meaning_search import search_terms
    assert search_terms("rent paid for bay 4 by Mateo Ruiz") == (["rent", "paid", "bay", "4", "Mateo", "Ruiz"], [])
