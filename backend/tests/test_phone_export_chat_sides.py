"""A conversation's PDF reads like the conversation screen (lx-chatreader F): the phone owner's messages on one
side, everyone else's on the other, decided as the screen decides it."""
from collections import Counter

from services.phone.exports.pdf import _row_html, chat_side

OWNER = {"is_owner": True}
OTHER = {"is_owner": False}


def row(**over):
    r = {"kind": "message", "direction": "unknown", "from": None, "time": {"full": "Jun 9, 2024 8:00:00 AM"},
         "phone": {"label": "C1"}, "app": "WhatsApp", "line": "A -> B", "body": "Synthetic text", "attachments": [],
         "record_uid": "r1"}
    r.update(over)
    return r


def test_direction_decides_when_recorded():
    assert chat_side(row(direction="outgoing", **{"from": OTHER})) == "own"
    assert chat_side(row(direction="incoming", **{"from": OWNER})) == "other"


def test_sender_decides_when_the_report_records_no_direction():
    assert chat_side(row(**{"from": OWNER})) == "own"
    assert chat_side(row(**{"from": OTHER})) == "other"
    assert chat_side(row()) == ""


def test_rows_carry_their_side_and_keep_their_words():
    own = _row_html(row(direction="outgoing", **{"from": OWNER}), Counter())
    other = _row_html(row(**{"from": OTHER}), Counter())
    unknown = _row_html(row(), Counter())
    assert own.startswith('<div class="row own">') and "Synthetic text" in own and "A -&gt; B" in own
    assert other.startswith('<div class="row other">')
    assert unknown.startswith('<div class="row">')
