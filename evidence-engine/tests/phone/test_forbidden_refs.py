"""Character references XML forbids (``&#x18;``, ``&#x0;``) must not stop the reading (forbidden_refs.py).

Synthetic report shaped like the real failure: a Password value written with control-character references,
followed by kinds that sort after Password. Before the fix every reader stopped at the first such reference and
nothing after it was read. No case material.
"""
import io

import pytest

from app.phone import capture as capture_mod
from app.phone.capture import Capture
from app.phone.counter import count_stream
from app.phone.counter_expat import count_stream as count_stream_expat
from app.phone.forbidden_refs import ForbiddenRefs
from app.phone.reconcile import reconcile
from app.phone.recount import Recount
from tests.phone.test_capture import NS, MemorySink

PASSWORD_VALUE = "_Ãï&#x18;¹N&#x4;&#x1F;I bplist00&#x0;&#0;&#x00;T$top"

REPORT = """<?xml version="1.0" encoding="utf-8"?>
<project id="p1" {ns}>
  <decodedData>
    <modelType type="Password">
      <model type="Password" id="pw1">
        <field name="Data" type="String">
          <value type="String">{pw}</value>
        </field>
        <field name="Label"><value type="String" note="a&#x1;b">kept &#x41;&#xD; valid</value></field>
      </model>
    </modelType>
    <modelType type="SMS">
      <model type="SMS" id="s1"><field name="Body"><value type="String"><![CDATA[in CDATA &#x0; is text]]></value></field></model>
      <model type="SMS" id="s2"><!-- a comment &#x0; --><field name="Body"><value type="String">second</value></field></model>
    </modelType>
    <modelType type="WirelessNetwork"><model type="WirelessNetwork" id="w1" /></modelType>
  </decodedData>
</project>
""".replace("{ns}", NS).replace("{pw}", PASSWORD_VALUE)


def _value_texts(body, out):
    if isinstance(body, list) and body and isinstance(body[0], str) and not body[0].startswith("@"):
        if body[0] == "value":
            out.append((body[1], body[2]))
        for c in body[3] or ():
            _value_texts(c, out)
    return out


def _capture(data):
    sink = MemorySink()
    res = Capture(sink).run(io.BytesIO(data))
    return sink, res


def test_password_value_with_forbidden_references_no_longer_stops_the_reading():
    data = REPORT.encode("utf-8")
    sink, res = _capture(data)
    assert res["parse_state"] == "complete", res["truncation"]
    types = sorted(r["model_type"] for r in sink.rows["r"].values())
    assert types == ["Password", "SMS", "SMS", "WirelessNetwork"]
    # the value is kept exactly as the report writes it
    values = _value_texts(sink.rows["r"][1]["body"], [])
    assert values[0][1] == PASSWORD_VALUE
    # an allowed reference is still decoded; a forbidden one in an attribute is kept as written
    assert values[1] == ({"type": "String", "note": "a&#x1;b"}, "kept A\r valid")
    # in CDATA and comments "&#" is plain text and is not touched
    sms1 = _value_texts(sink.rows["r"][2]["body"], [])
    assert sms1[0][1] == "in CDATA &#x0; is text"
    assert res["forbidden_refs"] == {"kept_as_written": 7,
                                     "by_code_point": {"U+0000": 3, "U+0001": 1, "U+0004": 1, "U+0018": 1,
                                                       "U+001F": 1}}


def test_counts_are_exact_against_both_counters_and_digests_cover_the_original_bytes():
    data = REPORT.encode("utf-8")
    sink, res = _capture(data)
    captured = Recount(sink.memory_rows(res["skeleton"], res["parse_state"])).run()
    for counter in (count_stream, count_stream_expat):
        source = counter(io.BytesIO(data))
        assert source["document"]["parse_state"] == "complete"
        assert source["document"]["bytes"] == len(data)
        assert source["document"]["forbidden_refs"]["kept_as_written"] == res["forbidden_refs"]["kept_as_written"]
        assert reconcile(source, captured) == ("exact", [])


@pytest.mark.parametrize("chunk", [1, 2, 3, 5, 7, 11, 64])
def test_any_chunk_boundary_gives_the_same_rows(monkeypatch, chunk):
    data = REPORT.encode("utf-8")
    whole, _ = _capture(data)
    monkeypatch.setattr(capture_mod, "CHUNK", chunk)
    split, res = _capture(data)
    assert res["parse_state"] == "complete"
    assert {o: r["body"] for o, r in split.rows["r"].items()} == {o: r["body"] for o, r in whole.rows["r"].items()}


@pytest.mark.parametrize("chunk", [1, 3, 9, 40, 41, 1000])
def test_filter_output_does_not_depend_on_chunking(chunk):
    data = REPORT.encode("utf-8") + b"<![CDATA[ &#x0; ]]> &#x2; <?pi &#x0; ?> &#x3;"
    f = ForbiddenRefs()
    out = b"".join(f.feed(data[i:i + chunk]) for i in range(0, len(data), chunk)) + f.close()
    g = ForbiddenRefs()
    assert out == g.feed(data) + g.close()
    assert b"<![CDATA[ &#x0; ]]> &amp;#x2; <?pi &#x0; ?> &amp;#x3;" in out


def test_a_report_without_forbidden_references_passes_through_unchanged():
    data = b'<a b="&#x41;">x &amp; &#10; &#x1F600; <![CDATA[&#x0;]]></a>'
    f = ForbiddenRefs()
    assert f.feed(data) + f.close() == data and f.summary() is None
