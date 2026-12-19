"""A denial of knowing someone is never stored as an association (synthetic case 83554f38, Okafor and Mateo Ruiz)."""
from app.pipeline.extract_entities import denial_type


def test_denials_read_from_the_interview_are_stored_as_denials():
    for quote in ("PELL: Do you know Mateo Ruiz?\nOKAFOR: Only from the news.",
                  "PELL: Do you know Mateo Ruiz?\nOKAFOR: No. Never met him.",
                  "Do you know Mateo Ruiz?\nOKAFOR: Honestly, no. Never met him.",
                  "PELL: Do you know Mateo Ruiz?\nOKAFOR: Let me think. Only from the news."):
        assert denial_type("ASSOCIATED_WITH", quote) == "DENIES_KNOWING", quote


def test_an_association_the_quote_supports_stays_and_other_types_are_untouched():
    assert denial_type("KNOWN_ASSOCIATE_OF", "Mateo Garza. He fixes my car out of his garage.") == "KNOWN_ASSOCIATE_OF"
    assert denial_type("ASSOCIATED_WITH", "Do you know Mateo Garza?\nOKAFOR: Yes, he fixes my car.") == "ASSOCIATED_WITH"
    assert denial_type("EMPLOYED_BY", "Do you know where he works? No.") == "EMPLOYED_BY"
    assert denial_type("ASSOCIATED_WITH", "Do you know where he works?\nOKAFOR: No.") == "ASSOCIATED_WITH"


def test_a_question_that_is_not_about_knowing_a_person_is_not_a_denial():
    # Both read on live cases: a question with no person in it, and "I know you said".
    assert denial_type("ASSOCIATED_WITH", "RISKY:Did you know?\nMARLON:\nNo. I didn't know.") == "ASSOCIATED_WITH"
    assert denial_type("KNOWN_ASSOCIATE_OF", "DETECTIVE: So I know you said there was a falling out between "
                       "Rico and Uzo, right?\nBOYKIN: No, actually, it was with Rachel.") == "KNOWN_ASSOCIATE_OF"
