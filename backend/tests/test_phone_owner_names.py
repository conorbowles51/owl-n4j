"""A phone's tag and its "Whose phone" card name the same person (pd-walk, 4 Dec 2026).

The cold walk of the phone screens found PH5 tagged "Tamsin C.?" (a contact entry) on Several phones together and
Around a moment while the phone list and Set up named Loupe's suggestion, "Fenna Merriweather". Both now come from one
rule, and a phone book's placeholder or a name with no letters is never offered as whose phone it is."""
from services.phone.overview import best_name, is_person_name, with_suggested_name


def cand(name, tier=1, occurrences=1):
    return {"candidate_kind": "name", "name": name, "tier": tier, "occurrences": occurrences, "basis_detail": {}}


def test_an_unconfirmed_owner_is_named_by_the_suggestion_the_card_shows():
    owner = {"name": "Tamsin C.", "name_basis": "contact_on_this_phone", "owner_basis": "extracted"}
    best = best_name([cand("Tamsin C.", tier=2, occurrences=300), cand("Fenna Merriweather", tier=1, occurrences=98)])
    out = with_suggested_name(owner, best)
    assert out["name"] == "Fenna Merriweather" and out["name_basis"] == "name_in_record"
    assert owner["name"] == "Tamsin C."  # the summary's own dict is not changed in place


def test_a_person_s_choice_is_never_replaced():
    owner = {"name": "Synthetic Owner", "name_basis": "set_by_person", "owner_basis": "manual"}
    assert with_suggested_name(owner, cand("Fenna Merriweather")) is owner


def test_with_no_suggested_name_the_owner_is_unchanged():
    owner = {"name": "Hpl_gz", "name_basis": "contact_on_this_phone", "owner_basis": "extracted"}
    assert with_suggested_name(owner, best_name([cand("…."), cand("🖤")])) is owner


def test_placeholders_and_letterless_names_are_not_offered():
    assert not is_person_name("_$!<Other>!$_") and not is_person_name("….") and not is_person_name("🖤")
    assert not is_person_name("  ") and not is_person_name(None)
    assert is_person_name("👹 Martinez") and is_person_name("J") and is_person_name("31 31")
    best = best_name([cand("_$!<Other>!$_", occurrences=900), cand("Carlos Yaque", occurrences=12)])
    assert best["name"] == "Carlos Yaque"
