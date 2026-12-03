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


def test_an_app_account_names_its_app_from_its_key():
    """lx-walkfix 3 Dec: a Snapchat account whose field word is "id" read "app id <uuid>"."""
    ident = {"kind": "app_user", "subkind": "id", "app": "snapchat", "display": "99999999-8888-4777-8666-555555555555"}
    assert labels.identifier_text(ident) == "Snapchat id 99999999-8888-4777-8666-555555555555"
    assert labels.title_identifier(ident) == "Snapchat user 99999999"
    assert labels.app_of("app:snapchat:id:x") == "snapchat" and labels.app_of("app:unknown-app:id:x") is None
