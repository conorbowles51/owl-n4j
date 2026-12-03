"""A message line names the app's sender of notices once (lx-walkfix H: the walk read
"System Message (System Message (the app's own notices))")."""
from services.phone import labels

SYS = {"kind": "app_user", "subkind": None, "display": "System Message"}


def test_the_apps_sender_of_notices_is_named_once():
    assert labels.label_text({"name": "System Message", "identifier": SYS, "is_owner": False}) == \
        "System Message (the app's own notices)"
    assert labels.label_text({"name": None, "identifier": SYS, "is_owner": False}) == \
        "System Message (the app's own notices)"


def test_a_person_keeps_name_and_identifier():
    assert labels.label_text({"name": "Synthetic Ana", "identifier": {"kind": "app_user", "subkind": None,
                                                                       "display": "ana1"}, "is_owner": False}) == \
        "Synthetic Ana (app id ana1)"
