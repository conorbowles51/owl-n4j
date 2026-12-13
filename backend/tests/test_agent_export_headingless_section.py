"""A report section holding only an exhibit (no heading, no text) is not listed as 'Section' in the contents."""
from services.agent.export_documents import document_html, sections


def _payload():
    return {"sections": [
        {"heading": "Payments to Okafor", "content": "Three payments.", "embeds": []},
        {"heading": "", "content": "", "embeds": [{"type": "table", "title": "Payment table", "data": {}}]},
    ]}


def test_exhibit_only_section_joins_the_section_before_it():
    got = sections(_payload())
    assert [s["heading"] for s in got] == ["Payments to Okafor"]
    assert [e["title"] for e in got[0]["embeds"]] == ["Payment table"]


def test_first_section_without_heading_takes_its_exhibit_title():
    payload = {"sections": [{"heading": "", "content": "", "embeds": [{"type": "table", "title": "Accounts", "data": {}}]}]}
    assert sections(payload)[0]["heading"] == "Accounts"


def test_contents_never_print_section_for_an_exhibit():
    payload = _payload()
    payload["document_layout"] = {"contents": True}
    assert ">Section<" not in document_html("Report", payload)
