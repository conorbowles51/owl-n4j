"""What the model sees of a tool result: the whole result when it fits, otherwise a stated page of it.

The run keeps every tool result whole (``AgentToolContext.result_store``). The model gets the same data unless the
serialized result is larger than its share of the model's context. Then the largest lists (or mappings) are cut to
a prefix that fits, and ``_paging`` states, for each one, its ``total``, how many items were ``returned`` and the
``next_page`` call that reads the rest from the stored result. Nothing is dropped without saying so: there is no
fixed item cut and no silent key or text cut.
"""
import json

from services.agent.json_utils import to_jsonable

PAGE_TOOL = "read_tool_result_page"
# Characters per model token for JSON tool output (UUIDs and punctuation tokenize densely); conservative.
CHARS_PER_TOKEN = 3
# Share of the model's context window that tool results may use over one run, leaving room for the prompts,
# the conversation and the answer.
RUN_CONTEXT_SHARE = 0.6
# Context window used when the model's is not recorded (models.llm_models): a conservative 128k tokens.
DEFAULT_CONTEXT_TOKENS = 128_000
# One tool message never takes more than this, so one large result cannot use up the run on its own. A full
# 100-row ledger page with provenance measured about 400,000 characters (lx-agent, BNB2), so it fits whole.
MAX_MESSAGE_CHARS = 600_000
# Never page below this: a page has room for at least a few items and the paging note.
MIN_MESSAGE_CHARS = 12_000
# A single text value larger than this is shown in part with its length stated (only when it alone cannot fit).
MAX_TEXT_CHARS = 20_000
NOTE_ROOM = 400  # characters kept for the note a cut adds
PAGING_METADATA = frozenset({'_paging', 'next_page'})
PAGED_SUMMARY = " This result is shown in part; _paging states what is not shown and how to read it."


def run_budget_chars(context_window_tokens=None):
    """Characters of tool results one run may send to a model with this context window."""
    tokens = context_window_tokens if isinstance(context_window_tokens, int) and context_window_tokens > 0 else DEFAULT_CONTEXT_TOKENS
    return int(tokens * CHARS_PER_TOKEN * RUN_CONTEXT_SHARE)


def message_budget_chars(run_budget, used_chars):
    """This message's share: what is left of the run budget, capped per message, never below the minimum page."""
    return max(min(MIN_MESSAGE_CHARS, int(run_budget) // 4), min(MAX_MESSAGE_CHARS, int(run_budget) - int(used_chars or 0)))


def _size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str))


def _pageable(value):
    """A list, or a mapping whose entries are all of one kind (labels to their fields, keys to counts). A mapping
    with fields of different kinds is a record (a result envelope with its totals): never cut."""
    if isinstance(value, list):
        return True
    if not isinstance(value, dict) or len(value) < 3:
        return False
    kinds = {type(item) for item in value.values()}
    return len(kinds) == 1 and kinds <= {dict, list, int, float}


def _sequences(value, path=()):
    """Every list and uniform mapping in a payload with its path."""
    found = []
    # The top of a tool's data or artifact is its record: never cut by key (its lists still page).
    record = isinstance(value, dict) and path in (("data",), ("artifact",))
    if path and not record and _pageable(value):
        found.append((path, value))
    children = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    for key, child in children:
        if key in PAGING_METADATA:
            continue
        if isinstance(child, (list, dict)):
            found.extend(_sequences(child, path + (key,)))
    return found


def _get(value, path):
    for key in path:
        if isinstance(value, list) and isinstance(key, str) and key.isdecimal():
            key = int(key)
        value = value[key]
    return value


def _canonical_path(value, path):
    normalized = []
    for key in path:
        if isinstance(value, list):
            if isinstance(key, str) and key.isdecimal():
                key = int(key)
            if isinstance(key, bool) or not isinstance(key, int) or key < 0:
                raise ValueError('List positions must be nonnegative integer indices.')
        normalized.append(key)
        value = value[key]
    return normalized


def _set(value, path, replacement):
    for key in path[:-1]:
        value = value[key]
    value[path[-1]] = replacement


def _slice(sequence, offset, count):
    if isinstance(sequence, list):
        return sequence[offset:offset + count]
    keys = list(sequence)[offset:offset + count]
    return {key: sequence[key] for key in keys}


def _fit_count(sequence, offset, room, at_least_one=True):
    """How many items from ``offset`` fit in ``room`` characters (at least one when any remain, unless told not to)."""
    items = list(sequence.items())[offset:] if isinstance(sequence, dict) else sequence[offset:]
    used, count = 2, 0
    for item in items:
        used += _size(item if isinstance(sequence, list) else {item[0]: item[1]}) + 1
        if used > room and (count or not at_least_one):
            break
        count += 1
        if used > room:
            break
    return count


def _note(path, total, offset, returned, result_id, *, unit='items'):
    remaining = total - offset - returned
    note = dict(path=list(path), total=total, offset=offset, returned=returned, remaining=remaining)
    if unit == 'characters':
        note['unit'] = unit
    if remaining > 0:
        note["next_page"] = dict(tool=PAGE_TOOL, result_id=result_id, path=list(path), offset=offset + returned)
        note["message"] = (f"Showing {returned} of {total} {unit} from offset {offset}; {remaining} more: call {PAGE_TOOL} "
                           "with next_page, or say the answer covers part of the result.")
    return note


def _texts(value, path=()):
    if isinstance(value, str):
        return [(path, value)]
    children = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    return [item for key, child in children if key not in PAGING_METADATA
            for item in _texts(child, path + (key,))]


def _text_count(value, room):
    """Count characters using their encoded JSON size, including escaped newlines and quotes."""
    low, high = 0, len(value)
    while low < high:
        mid = (low + high + 1) // 2
        if _size(value[:mid]) <= room:
            low = mid
        else:
            high = mid - 1
    return low


def _fit_payload(safe, budget_chars, result_id, *, source_path=lambda path: path, protected_sequences=()):
    """Fit data while keeping every existing paging instruction immutable and addressable."""
    notes = list(safe.pop('_paging', []) or [])
    done = set(protected_sequences)
    while _size(safe) + _size(notes) + 20 > budget_chars:
        candidates = [(p, s) for p, s in _sequences(safe) if p not in done and len(s) > 1]
        if not candidates:
            break
        sequence_path, sequence = max(candidates, key=lambda item: _size(item[1]))
        done.add(sequence_path)
        room = budget_chars - (_size(safe) - _size(sequence)) - _size(notes) - NOTE_ROOM
        count = _fit_count(sequence, 0, room, at_least_one=False) if room > 0 else 0
        if count >= len(sequence):
            continue
        _set(safe, sequence_path, _slice(sequence, 0, count))
        notes.append(_note(source_path(sequence_path), len(sequence), 0, count, result_id))
    trimmed = set()
    while _size(safe) + _size(notes) + 20 > budget_chars:
        texts = [(p, value) for p, value in _texts(safe) if p and p not in trimmed and len(value) > 100]
        if not texts:
            break
        text_path, value = max(texts, key=lambda item: _size(item[1]))
        trimmed.add(text_path)
        room = budget_chars - (_size(safe) - _size(value)) - _size(notes) - NOTE_ROOM - 100
        count = _text_count(value, max(2, room))
        _set(safe, text_path, value[:count])
        notes.append(_note(source_path(text_path), len(value), 0, count, result_id, unit='characters'))
    if notes:
        # Finish the text of an included item before advancing to the next item/page.
        safe['_paging'] = sorted(notes, key=lambda note: note.get('unit') != 'characters')
    return safe


def sequence_paths(view):
    """Every part of a stored result that can be read by page, with its number of items, largest first."""
    found = [(list(path), len(sequence)) for path, sequence in _sequences(to_jsonable(view))]
    return sorted(found, key=lambda item: -item[1])


def page_for_model(data, *, budget_chars, result_id=None, offset=0, path=None):
    """``data`` whole when it fits ``budget_chars``; otherwise its largest sequences cut to fit, with ``_paging``.

    ``path``/``offset``: page one sequence of a stored result from ``offset`` (the next-page tool)."""
    safe = to_jsonable(data)
    if path is not None:
        path = _canonical_path(safe, path)
        sequence = _get(safe, path) if path else safe
        if not isinstance(sequence, (list, dict, str)):
            raise ValueError("That path is not a list, mapping or text value in this result.")
        total = len(sequence)
        if offset < 0 or offset > total:
            raise ValueError(f"Use an offset from 0 to {total}.")
        if isinstance(sequence, str):
            count = _text_count(sequence[offset:], max(64, budget_chars - 1_000))
            return dict(text=sequence[offset:offset + count],
                        _paging=[_note(path, total, offset, count, result_id, unit='characters')])
        count = _fit_count(sequence, offset, budget_chars - 1_000)
        def original_path(local):
            if local and local[0] == 'items':
                tail = list(local[1:])
                if tail and isinstance(sequence, list):
                    tail[0] += offset
                return tuple(path) + tuple(tail)
            return local
        return _fit_payload(dict(items=_slice(sequence, offset, count),
                                 _paging=[_note(path, total, offset, count, result_id)]),
                            budget_chars, result_id, source_path=original_path, protected_sequences={('items',)})
    if _size(safe) <= budget_chars:
        return safe
    if not isinstance(safe, dict):
        safe = {"value": safe}
    return _fit_payload(safe, budget_chars, result_id)


def model_view(data, artifact=None):
    """What one tool call puts before the model, before paging: its data, and the artifact it built if any, each
    with a readable amount beside every minor-unit figure (``with_readable_amounts``)."""
    view = {"data": with_readable_amounts(to_jsonable(data))}
    if artifact:
        view["artifact"] = with_readable_amounts(to_jsonable(artifact))
    return view


def _readable(value, currency):
    from services.phone.link_edges import format_minor
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    text = str(value).strip()
    if not (text.isdigit() or (text.startswith("-") and text[1:].isdigit())):
        return None
    try:
        return format_minor(int(text), currency)
    except Exception:  # noqa: BLE001 - an unknown currency keeps the minor figure alone
        return None


def with_readable_amounts(value, currency=None):
    """``value`` with ``amount: "MXN 1,463,536.83"`` beside ``amount_minor: "146353683"`` (``credits`` beside
    ``credits_minor``, and so on) wherever the record, or the record holding it, states its currency. A field of
    that name already present is kept. Measured 11 Nov 2026 (BNB2 run 59672695 replays): the ledger tools gave
    only minor units and answers stated payments 100x their amount (146,353,683.00 for MXN 1,463,536.83)."""
    if isinstance(value, list):
        return [with_readable_amounts(item, currency) for item in value]
    if not isinstance(value, dict):
        return value
    own = value.get("currency")
    if isinstance(own, str) and len(own.strip()) == 3:
        currency = own.strip().upper()
    out = {}
    for key, item in value.items():
        out[key] = with_readable_amounts(item, currency) if isinstance(item, (dict, list)) else item
        if currency and isinstance(key, str) and key.endswith("_minor") and len(key) > 6:
            base = key[:-6]
            if base not in value:
                text = _readable(item, currency)
                if text is not None:
                    out[base] = text
    return out


def context_window_for(model_id):
    """The model's recorded context window in tokens (models.llm_models), or None when it is not recorded."""
    try:
        from models.llm_models import get_model_by_id
        model = get_model_by_id(model_id) if model_id else None
    except Exception:  # noqa: BLE001 - an unknown model uses the conservative default
        return None
    return getattr(model, "context_window", None)


# lx-agentfit R2 (item R): a result as the model reads it, without empty fields and with each list of records as one
# table (its column names once, then one row per record). A record's every value and link stays, in its own row.
# Measured on the recorded runs' results before it ships (headless/LX-AGENTFIT-STATUS.md, R2).
TABLE_MIN_ROWS = 3
TABLE_MAX_COLUMNS = 60


def _empty(value):
    return value is None or value == "" or value == [] or value == {}


def compact_for_model(value):
    """``value`` without empty fields (None, "", [], {}), each list of three or more records as
    {"columns": [...], "rows": [[...], ...]} (a record without a column has null there). Numbers, booleans and
    zeros are kept; nothing else is dropped or shortened."""
    if isinstance(value, dict):
        return {key: compact_for_model(item) for key, item in value.items() if not _empty(item)}
    if isinstance(value, list):
        items = [compact_for_model(item) for item in value]
        if len(items) >= TABLE_MIN_ROWS and all(isinstance(item, dict) for item in items):
            columns = list(dict.fromkeys(key for item in items for key in item))
            if 0 < len(columns) <= TABLE_MAX_COLUMNS:
                return {"columns": columns, "rows": [[item.get(key) for key in columns] for item in items]}
        return items
    return value


def tool_message_payload(*, result_id, summary, data, artifact=None, budget_chars=MAX_MESSAGE_CHARS):
    """The tool message the model reads: the whole view when it fits ``budget_chars``, otherwise a stated page.

    Every tool, ledger tools included, goes through the same budget. Ledger pages keep their own
    total_matching/next_offset; when even one ledger page is larger than the budget it is paged here too."""
    paged_summary = (summary + PAGED_SUMMARY).strip()
    # The envelope around the page is part of the message too: the page gets what is left of the budget.
    envelope = _size({"result_id": result_id, "summary": paged_summary, "data": None, "artifact": None,
                      "_paging": None})
    view = page_for_model(model_view(data, artifact), budget_chars=max(1_000, budget_chars - envelope),
                          result_id=result_id)
    payload = {"result_id": result_id, "summary": summary, "data": view.get("data"),
               "artifact": view.get("artifact")}
    if view.get("_paging"):
        payload["_paging"] = view["_paging"]
        payload["summary"] = paged_summary
    from services.agent import fit
    if fit.on("R"):
        payload["data"] = compact_for_model(payload["data"])
        if payload.get("artifact") is not None:
            payload["artifact"] = compact_for_model(payload["artifact"])
    return payload


def tool_data_for_model(name, data, *, result_id=None, budget_chars=MAX_MESSAGE_CHARS):
    """The data part only (kept for callers that page data alone)."""
    return page_for_model(data, budget_chars=budget_chars, result_id=result_id)
