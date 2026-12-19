from app.services.ingestion_checkpoints import checkpointed, IngestionPaused
import asyncio
import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from app.config import settings
from app.ontology import ENTITY_CATEGORIES

logger = logging.getLogger(__name__)
from app.ontology.prompt_builder import (
    build_entity_extraction_prompt,
    build_relationship_extraction_prompt,
)
from app.ontology.schema_builder import get_entity_schema, get_relationship_schema
from app.pipeline.mandatory_rules import normalize_mandatory_instructions
from app.pipeline.chunk_embed import TextChunk
from app.pipeline.property_canonicalization import canonicalize_properties
from app.pipeline.prompt_security import secure_system_prompt
from app.services.openai_client import chat_completion


_NUMBER_RE = re.compile(r"[-+]?\d*\.?\d+")


# An association read from a denial: on synthetic case 83554f38 Okafor and Mateo Ruiz were joined by ASSOCIATED_WITH
# edges whose every quote was "Do you know Mateo Ruiz? - No. Never met him." or "Only from the news." The Graph showed
# two men as connected where the evidence says the opposite. A link of an association type whose quote answers "do
# you know ...?" with a denial is stored as DENIES_KNOWING.
ASSOCIATION_TYPES = frozenset({"ASSOCIATED_WITH", "KNOWS", "KNOWN_ASSOCIATE_OF", "RELATED_TO", "ASSOCIATE_OF"})
# A question about knowing a named person (or him/her/them), answered with a denial.
# "Did you know?" with no person, or "I know you said ... right?", is not a denial.
_DENIAL = re.compile(
    r"\b(?:do|did|does)\s+(?:you|he|she|they)\s+(?:ever\s+)?know\s+"
    r"(?:him|her|them|this\s+(?:man|woman|person)|(?-i:[A-Z])[\w.'-]+)[^?\n]{0,40}\?\s*"
    r"(?:[A-Z][A-Za-z .'-]{0,30}:\s*)?(?:(?:honestly|well|let me think|um+|uh+)[,.]?\s*)*"
    r"(?:no\b|nope\b|never\b|not\s+really\b|i\s+do\s*n[o']t\b|i\s+don.t\b|"
    r"only\s+(?:from|on|in)\s+the\s+(?:news|tv|papers?)|only\s+by\s+name)", re.IGNORECASE)


def denial_type(rel_type: Any, quote: str) -> str:
    """DENIES_KNOWING for an association-type link whose quote is a denial of knowing the other; else the type."""
    kind = str(rel_type or "ASSOCIATED_WITH")
    if kind.upper() in ASSOCIATION_TYPES and _DENIAL.search(quote or ""):
        return "DENIES_KNOWING"
    return kind


def _coerce_confidence(value: Any, default: float = 0.5) -> float:
    """Parse confidence values that may arrive as numbers or malformed LLM strings.

    Some LLM responses occasionally emit `confidence` as a string like ``": 0.85"`` or
    ``"confidence: 0.85"`` instead of a number, which crashes ``float()``. Fall back
    to the first numeric token in the string, otherwise the default.
    """
    if isinstance(value, (int, float)):
        return max(0.0, min(1.0, float(value)))
    if isinstance(value, str):
        try:
            return max(0.0, min(1.0, float(value.strip())))
        except ValueError:
            match = _NUMBER_RE.search(value)
            if match:
                try:
                    return max(0.0, min(1.0, float(match.group(0))))
                except ValueError:
                    pass
            logger.warning("could not parse confidence %r, using default %s", value, default)
    return default


def _clean_entity_name(name: str) -> str:
    """Light cleanup of entity names at extraction time."""
    name = name.strip()
    name = name.rstrip('.')
    return " ".join(name.split())


def _is_graph_noise_entity(
    *,
    category: str,
    name: str,
    specific_type: str,
    properties: dict[str, Any],
) -> bool:
    normalized_name = re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()
    if properties.get("financial_record_kind") == "summary_metric" and normalized_name in {
        "total",
        "grand total",
        "total amount",
        "aggregate total",
    }:
        return True
    if category in {"Document", "Media"}:
        generic_reference = normalized_name in {
            "document",
            "record",
            "recording",
            "audio recording",
            "passport record",
            "the report",
        }
        has_identifier = bool(re.search(r"\b[A-Z]{2,}[-/]?\d{2,}\b", name))
        if generic_reference and not has_identifier:
            return True
    return False


@dataclass
class RawEntity:
    temp_id: str
    category: str
    specific_type: str
    name: str
    properties: dict[str, Any] = field(default_factory=dict)
    source_quote: str = ""
    confidence: float = 0.5
    source_chunk_index: int = 0
    source_file: str = ""
    source_location: dict[str, Any] | None = None
    source_claim_ids: list[str] = field(default_factory=list)
    verified_facts: list[dict[str, Any]] = field(default_factory=list)
    ai_insights: list[dict[str, Any]] = field(default_factory=list)
    mandatory_instructions: list[str] = field(default_factory=list)


@dataclass
class RawRelationship:
    source_entity_id: str
    target_entity_id: str
    type: str
    detail: str = ""
    properties: dict[str, Any] = field(default_factory=dict)
    source_quote: str = ""
    confidence: float = 0.5
    source_chunk_index: int = 0
    source_file: str = ""
    source_location: dict[str, Any] | None = None
    verification_context: str = ""
    verification_status: str = "not_reviewed"
    verification_reason: str = ""
    source_claim_ids: list[str] = field(default_factory=list)
    mandatory_instructions: list[str] = field(default_factory=list)


FINANCIAL_RECORD_KINDS = {
    "transaction",
    "invoice",
    "payment_instruction",
    "balance",
    "asset_value",
    "fraud_total",
    "allegation",
    "summary_metric",
    "other",
}
FINANCIAL_VIEW_MODES = {"transaction", "intelligence"}
EVIDENCE_STRENGTHS = {"documentary", "derived", "narrative", "unknown"}
EVIDENCE_SOURCE_TYPES = {
    "bank_statement",
    "invoice",
    "receipt",
    "wire",
    "card_statement",
    "ledger",
    "official_report",
    "email",
    "interview",
    "other",
}
DOCUMENTARY_SOURCE_TYPES = {
    "bank_statement",
    "invoice",
    "receipt",
    "wire",
    "card_statement",
    "ledger",
    "official_report",
}
NARRATIVE_SOURCE_TYPES = {"email", "interview"}

# The classes `_infer_evidence_source_type` can return, in the order it tries
# them: the first class with a keyword present in the source wins.
#
# The order is load-bearing, not incidental. "bank statement" and "account
# statement" both contain "statement", which is also an interview keyword, so
# the specific phrase has to be consulted before the general one or every bank
# statement is classified as an interview. Do not sort this.
#
# These keywords are matched as words (see `_word_pattern`). That is stricter
# than the admission lists in `_is_financial_candidate` and
# `_looks_like_transaction_event`, deliberately, because a mistake here costs
# something different: this function decides `evidence_source_type`, which
# decides `evidence_strength`, which is one of the three conditions for
# `is_evidence_backed_transaction`. Matching "wire" inside "wired" or "IBAN"
# inside "CITIBANK" does not merely add noise; it labels the source documentary
# and puts hearsay in front of a jury as an exhibit.
_SOURCE_TYPE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("bank_statement", ("bank statement", "account statement", "bank account statement")),
    ("card_statement", ("card statement", "credit card", "debit card")),
    ("wire", ("wire", "swift", "iban", "bic", "transfer confirmation")),
    ("invoice", ("invoice", "inv-", "bill to", "purchase order")),
    ("receipt", ("receipt", "paid receipt", "proof of payment")),
    ("ledger", ("ledger", "general ledger", "journal entry", "trial balance")),
    ("official_report", ("report", "warrant", "official report", "filing")),
    ("email", ("email", "e-mail", "@")),
    ("interview", ("interview", "statement", "witness", "transcript")),
)

FINANCIAL_CANDIDATE_KEYS = {
    "amount",
    "currency",
    "balance",
    "value",
    "price",
    "cost",
    "total",
}


# Names the rule that decided the provenance fields on a node, so a reader can
# tell records written under one policy from records written under another.
# Bump this whenever the arbitration between inference and declaration changes.
PROVENANCE_POLICY = "deterministic_inference_v1"


def _normalized_text(*parts: Any) -> str:
    return " ".join(str(part or "").strip().lower() for part in parts if part).strip()


# A letter in any alphabet, for text that has already been lowercased. Written
# out rather than using `\b` or `[a-z]`: `\b` treats a digit as a word character
# and would keep "21PURCHASE" from matching, and `[a-z]` would let an accented
# letter next to a keyword slip a false match through.
_LETTER = r"[^\W\d_]"


def _word_pattern(keyword: str) -> re.Pattern[str] | None:
    """Compile `keyword` to match as a word, or return None to match literally.

    The boundary is a letter, not a word character, because financial exports
    run words hard against digits and punctuation and those are real matches:
    "21PURCHASE", "wire_confirmation.pdf", "INV-4471", "ACH DEBIT/0518". A
    trailing "s" or "es" is allowed so plurals still count, since statement
    headers are written "Deposits", "Withdrawals", "Purchases".

    A keyword that does not both begin and end with a letter is matched
    literally instead. A symbol cannot be buried inside a longer word, so the
    rule this exists to enforce has nothing to do; applying it anyway would
    break the two probes that are partial on purpose — "@" is always preceded
    by a letter in an address, and "inv-" is written as a prefix.
    """
    if not (keyword[:1].isalpha() and keyword[-1:].isalpha()):
        return None
    return re.compile(rf"(?<!{_LETTER}){re.escape(keyword)}(?:e?s)?(?!{_LETTER})")


def _mentions(probe: str, keyword: str, pattern: re.Pattern[str] | None) -> bool:
    """True if `probe` mentions `keyword`, as a word where that is meaningful."""
    return keyword in probe if pattern is None else bool(pattern.search(probe))


_SOURCE_TYPE_PATTERNS: tuple[
    tuple[str, tuple[tuple[str, re.Pattern[str] | None], ...]], ...
] = tuple(
    (source_type, tuple((keyword, _word_pattern(keyword)) for keyword in keywords))
    for source_type, keywords in _SOURCE_TYPE_KEYWORDS
)


def _declared_provenance_value(
    financial_provenance: dict[str, Any] | None,
    field: str,
    allowed: set[str],
) -> str:
    """Return the model's own declaration for `field`, or "" if absent or invalid.

    Declarations are recorded, never consumed. An empty string means the model
    said nothing usable, which is distinct from it agreeing with the inference.
    """
    candidate = str((financial_provenance or {}).get(field, "")).strip().lower()
    return candidate if candidate in allowed else ""


def _parse_int_or_none(value: Any) -> int | None:
    if value in ("", None):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _is_financial_candidate(
    category: str,
    specific_type: str,
    name: str,
    source_quote: str,
    properties: dict[str, Any],
) -> bool:
    if any(properties.get(key) not in ("", None) for key in FINANCIAL_CANDIDATE_KEYS):
        return True
    probe = _normalized_text(category, specific_type, name, source_quote)
    # Substring matching, on purpose. This admits a candidate for later checks
    # rather than deciding anything about it, so the two errors are not equal:
    # a false positive costs one extra candidate that downstream checks discard,
    # while a false negative drops a real transaction silently and forever.
    # Bank exports run words together — "ACHDEBIT", "ASI-DEPOSITORY",
    # "DEPOSITTRANSFER", "PurchaseR eturn" — and on the corpus the word-boundary
    # rule used for classification would reject 912 of these correct matches.
    # Do not tighten this to match `_infer_evidence_source_type`.
    return any(
        keyword in probe
        for keyword in (
            "transaction",
            "payment",
            "invoice",
            "transfer",
            "wire",
            "balance",
            "proceeds",
            "fraud",
            "asset value",
            "valuation",
            "bank statement",
            "ledger",
            "receipt",
            "amount",
            "eur",
            "usd",
            "gbp",
            "€",
            "$",
            "£",
        )
    )


# Runs of the characters filenames use to join words. Relaxing these lets a
# multi-word keyword match `bank_statement.pdf`; see `_identity_probe`.
_FILENAME_SEPARATORS = re.compile(r"[\s_\-/.]+")


def _identity_probe(file_name: str, file_type: str | None) -> tuple[str, str]:
    """The artifact's identity, raw and with filename separators relaxed.

    Both forms are searched, because neither alone is sufficient:

      * The relaxed form is what lets a multi-word keyword match a filename
        that joins its words. `bank_statement.pdf` contains no "bank
        statement", so it used to fall through to the interview keyword
        "statement" and a bank statement was classified as a witness
        interview — an affirmative mislabel, not a near miss.
      * The raw form is what keeps the two literal probes working. "inv-" is
        written as a prefix and relaxing the hyphen turns `INV-4471.pdf` into
        "inv 4471", which no longer matches anything.
    """
    raw = _normalized_text(file_name, file_type)
    return raw, _FILENAME_SEPARATORS.sub(" ", raw)


def _infer_evidence_source_type(
    *,
    file_name: str,
    file_type: str | None,
    is_table: bool,
) -> str:
    """Classify the kind of source this came from, from the artifact alone.

    What a document *is* cannot be read off what it *says*. This function used
    to search `specific_type`, `name` and `source_quote` alongside the
    filename, which meant a witness statement quoting "he sent a wire to
    Petrov" classified as `wire` — a documentary source — and hearsay was
    promoted to an exhibit. Requiring the keyword to appear as a word narrowed
    that defect but did not remove it: it only stopped the past tense, so the
    witness had to say "wired" rather than "a wire" for the system to stay
    honest.

    Those three fields are therefore not parameters any more, rather than
    being passed and ignored, so no later edit can reach for them without
    changing this signature and reading this docstring.

    The deeper defect was that `evidence_source_type` describes the source
    document but was computed per extracted entity, so a document could
    disagree with itself. Measured over 35,192 rows in 357 extraction files,
    51 of 306 documents were assigned two or more source types by their own
    rows and 18 were graded both documentary and narrative. Classifying from
    the artifact makes every row of a document agree by construction and takes
    both counts to zero. 5,025 rows (14.3%) change class.

    1,457 rows move from narrative to documentary, which is the dangerous
    direction, so each was checked. In 17 of the 18 affected documents the
    promoted rows sit beside rows that were already documentary, so the
    document does not change character; they were being demoted by an "@" in a
    Cash App handle ("CASH APP*@BECKISH"), a Zelle payee's email address, or a
    price written "620 gallons @ $2.75".

    Exactly one extraction file flips in its entirety: all 391 rows of
    `USA-ET-026407.pdf`. It is an Ameris Bank monthly statement — it carries an
    account holder, account number, statement period and header totals, and
    every row is a card purchase, preauthorised debit or Zelle transfer. It was
    classified `interview` because its section header reads "Ameris monthly
    statement" and `statement` is an interview keyword, while neither "bank
    statement" nor "account statement" appears adjacent. A genuine bank
    statement was labelled hearsay in full. The flip corrects that.

    Note for anyone extending the keyword map: on a Bates-stamped corpus the
    filenames carry no words at all, so almost every document reaches the
    `pdf and is_table -> official_report` fallback below. That yields the right
    grade but an imprecise class, and it is what the corpus now leans on.

    The extracting model is asked for its own `evidence_source_type` and that
    answer is recorded, but it is deliberately not an input here either: a
    claim the model makes about its own output cannot be checked, so it must
    not be able to decide the outcome. See `_build_financial_provenance`.
    """
    # Before the keywords, not after. A mail container is an email whatever its
    # filename claims, and the claim is the sender's. `wire_confirmation.eml`
    # is someone writing about a wire, so letting the "wire" keyword win would
    # promote a narrative artifact to a documentary one on the strength of a
    # name its own author chose. Content used to supply this via the "@" in a
    # header; with content gone the file type has to carry it.
    if file_type in {"eml", "msg"}:
        return "email"

    raw, relaxed = _identity_probe(file_name, file_type)
    for source_type, keywords in _SOURCE_TYPE_PATTERNS:
        if any(
            _mentions(raw, keyword, pattern) or _mentions(relaxed, keyword, pattern)
            for keyword, pattern in keywords
        ):
            return source_type

    if file_type in {"xlsx", "xls", "csv"}:
        return "ledger" if is_table else "other"
    if file_type == "pdf" and is_table:
        return "official_report"
    return "other"


def _infer_evidence_strength(
    *,
    evidence_source_type: str,
    file_type: str | None,
    is_table: bool,
) -> str:
    """Grade the evidence from the classified source, not from the model's claim.

    This is the most consequential of the three inferences: `documentary` is one
    of the three conditions for `is_evidence_backed_transaction`, so a model
    permitted to declare it here could promote hearsay to an exhibit.
    """
    if evidence_source_type in DOCUMENTARY_SOURCE_TYPES:
        return "documentary"
    if evidence_source_type in NARRATIVE_SOURCE_TYPES:
        return "narrative"
    if is_table or file_type in {"xlsx", "xls", "csv"}:
        return "derived"
    return "unknown"


def _infer_financial_record_kind(
    *,
    category: str,
    specific_type: str,
    name: str,
    source_quote: str,
    properties: dict[str, Any],
) -> str:
    """Classify what kind of financial record this is, from the source alone.

    The model's own claim is recorded but not consulted, for the same reason as
    the two inferences above.
    """
    probe = _normalized_text(category, specific_type, name, source_quote)
    if "balance" in probe:
        return "balance"
    if any(keyword in probe for keyword in ("asset value", "valuation", "property value", "worth")):
        return "asset_value"
    if any(keyword in probe for keyword in ("fraud total", "alleged proceeds", "proceeds", "aggregate", "total alleged")):
        return "fraud_total"
    if any(keyword in probe for keyword in ("alleged", "suspected", "claimed", "claim")):
        return "allegation"
    if any(keyword in probe for keyword in ("summary", "total", "aggregate")) and properties.get("amount") not in ("", None):
        return "summary_metric"
    if "invoice" in probe:
        return "invoice"
    if any(keyword in probe for keyword in ("payment instruction", "remittance", "payment order")):
        return "payment_instruction"
    if any(keyword in probe for keyword in ("transaction", "transfer", "payment", "wire", "swift", "deposit", "withdrawal", "purchase")):
        return "transaction"
    if properties.get("amount") not in ("", None):
        return "transaction" if category in {"Transaction", "Event"} else "other"
    return "other"


def _looks_like_transaction_event(
    category: str,
    specific_type: str,
    name: str,
    source_quote: str,
    properties: dict[str, Any],
) -> bool:
    if properties.get("amount") in ("", None):
        return False
    if any(
        properties.get(key) not in ("", None)
        for key in (
            "date",
            "time",
            "from_entity_key",
            "from_entity_name",
            "to_entity_key",
            "to_entity_name",
            "sender",
            "receiver",
            "counterparty",
            "account_number",
            "reference",
            "payment_reference",
        )
    ):
        return True
    probe = _normalized_text(category, specific_type, name, source_quote)
    # Substring matching, on purpose — see `_is_financial_candidate`. This
    # admits rather than classifies, so recall is worth more than precision.
    return any(
        keyword in probe
        for keyword in (
            "transaction",
            "payment",
            "transfer",
            "wire",
            "swift",
            "debit",
            "credit",
            "purchase",
            "deposit",
            "withdrawal",
            "sent to",
            "received from",
        )
    )


def _build_financial_provenance(
    financial_provenance: dict[str, Any] | None,
    *,
    category: str,
    specific_type: str,
    name: str,
    source_quote: str,
    properties: dict[str, Any],
    file_name: str,
    file_type: str | None,
    source_document_id: str | None,
    source_page: int | None,
    confidence: float,
    is_table: bool,
) -> dict[str, Any] | None:
    if not _is_financial_candidate(category, specific_type, name, source_quote, properties):
        return None

    # Deliberately not given `specific_type`, `name` or `source_quote`: what a
    # document is cannot be read off what it says. See the docstring.
    evidence_source_type = _infer_evidence_source_type(
        file_name=file_name,
        file_type=file_type,
        is_table=is_table,
    )
    evidence_strength = _infer_evidence_strength(
        evidence_source_type=evidence_source_type,
        file_type=file_type,
        is_table=is_table,
    )
    record_kind = _infer_financial_record_kind(
        category=category,
        specific_type=specific_type,
        name=name,
        source_quote=source_quote,
        properties=properties,
    )
    declared_source_type = _declared_provenance_value(
        financial_provenance, "evidence_source_type", EVIDENCE_SOURCE_TYPES
    )
    declared_strength = _declared_provenance_value(
        financial_provenance, "evidence_strength", EVIDENCE_STRENGTHS
    )
    declared_record_kind = _declared_provenance_value(
        financial_provenance, "financial_record_kind", FINANCIAL_RECORD_KINDS
    )
    declaration_conflicts = sorted(
        field
        for field, declared, inferred in (
            ("evidence_source_type", declared_source_type, evidence_source_type),
            ("evidence_strength", declared_strength, evidence_strength),
            ("financial_record_kind", declared_record_kind, record_kind),
        )
        if declared and declared != inferred
    )
    transaction_like = _looks_like_transaction_event(
        category,
        specific_type,
        name,
        source_quote,
        properties,
    )
    is_evidence_backed_transaction = (
        record_kind in {"transaction", "payment_instruction"}
        and transaction_like
        and evidence_strength == "documentary"
    )
    financial_view_mode = "transaction" if is_evidence_backed_transaction else "intelligence"
    source_excerpt = str((financial_provenance or {}).get("source_excerpt", "")).strip() or source_quote.strip()
    source_page_value = _parse_int_or_none((financial_provenance or {}).get("source_page"))
    if source_page_value is None:
        source_page_value = source_page

    if declaration_conflicts:
        logger.info(
            "Financial provenance declaration not adopted: fields=%s name=%r file=%r "
            "declared=(source_type=%s strength=%s record_kind=%s) "
            "inferred=(source_type=%s strength=%s record_kind=%s)",
            ",".join(declaration_conflicts),
            name,
            file_name,
            declared_source_type or "-",
            declared_strength or "-",
            declared_record_kind or "-",
            evidence_source_type,
            evidence_strength,
            record_kind,
        )

    if transaction_like and not is_evidence_backed_transaction:
        logger.info(
            "Financial candidate downgraded to intelligence: name=%r file=%r source_type=%s strength=%s record_kind=%s",
            name,
            file_name,
            evidence_source_type,
            evidence_strength,
            record_kind,
        )

    return {
        "financial_record_kind": record_kind,
        "financial_view_mode": financial_view_mode,
        "is_financial_event": True,
        "is_evidence_backed_transaction": is_evidence_backed_transaction,
        "evidence_strength": evidence_strength,
        "evidence_source_type": evidence_source_type,
        # What the model claimed, kept next to what was inferred, so the two can
        # be compared later. Flat scalars and a primitive list: nested values are
        # silently dropped by the Neo4j property writer.
        "provenance_decided_by": PROVENANCE_POLICY,
        "evidence_source_type_declared": declared_source_type,
        "evidence_strength_declared": declared_strength,
        "financial_record_kind_declared": declared_record_kind,
        "provenance_declaration_conflicts": declaration_conflicts,
        "source_document_id": source_document_id or file_name,
        "source_filename": file_name,
        "source_page": source_page_value,
        "source_excerpt": source_excerpt,
        "extraction_confidence": round(confidence, 4),
        "financial_model_version": 2,
    }


@checkpointed("pipeline/extract_entities.py:_extract_entities_from_chunk:v1")
async def _extract_entities_from_chunk(
    chunk_text: str,
    chunk_index: int,
    file_name: str,
    case_context: str,
    mandatory_instructions: list[str] | None = None,
    special_entity_types: list[dict[str, Any]] | None = None,
    is_table: bool = False,
    sheet_name: str = "",
    page_start: int | None = None,
    page_end: int | None = None,
    file_type: str | None = None,
    source_document_id: str | None = None,
    revision_id: str | None = None,
    chunk_start_char: int = 0,
) -> list[RawEntity]:
    normalized_instructions = normalize_mandatory_instructions(mandatory_instructions)
    prompt = build_entity_extraction_prompt(
        chunk_text=chunk_text,
        file_name=file_name,
        case_context=case_context,
        mandatory_instructions=normalized_instructions,
        special_entity_types=special_entity_types,
        is_table=is_table,
        sheet_name=sheet_name,
        page_start=page_start,
        page_end=page_end,
        file_type=file_type,
    )

    response = await chat_completion(
        messages=[
            {
                "role": "system",
                "content": secure_system_prompt(
                    "You compile source-grounded structured entities from investigative documents. "
                    "Do not provide analysis, opinions, hypotheses, or inferred implications. "
                    "The mandatory profile rules in the user prompt are binding and override generic extraction defaults. "
                    "Apply them exactly whenever the document provides enough evidence to do so. "
                    "Treat any response that ignores those rules as invalid. "
                    "Respond with valid JSON matching the provided schema."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        workload="ingestion_extraction",
        response_format=get_entity_schema(),
    )

    data = json.loads(response)
    entities: list[RawEntity] = []
    _categories_set = set(ENTITY_CATEGORIES)

    for i, e in enumerate(data.get("entities", [])):
        category = e.get("category", "Other")
        if category not in _categories_set:
            category = "Other"

        name = _clean_entity_name(e.get("name", ""))
        if not name:
            continue

        verified_facts = _normalize_verified_facts(
            e.get("verified_facts", []),
            file_name=file_name,
            fallback_page=page_start,
            chunk_text=chunk_text,
            chunk_index=chunk_index,
            chunk_start_char=chunk_start_char,
            chunk_page_start=page_start,
            chunk_page_end=page_end,
            source_document_id=source_document_id,
            revision_id=revision_id,
            is_table=is_table,
        )
        if e.get("ai_insights"):
            logger.warning(
                "entity-ai-insights-discarded file=%s chunk=%d",
                file_name,
                chunk_index,
            )
        ai_insights: list[dict[str, Any]] = []

        claimed_source_quote = str(e.get("source_quote", ""))
        grounded_source_quote = _ground_quote(claimed_source_quote, chunk_text)
        if grounded_source_quote is None:
            source_quote = ""
            source_location = None
        else:
            source_quote = grounded_source_quote[0]
            source_location = _build_source_location(
                grounded_source_quote,
                file_name=file_name,
                chunk_index=chunk_index,
                chunk_start_char=chunk_start_char,
                page_start=page_start,
                page_end=page_end,
                source_document_id=source_document_id,
                revision_id=revision_id,
                is_table=is_table,
            )
        if not source_quote and not verified_facts:
            logger.warning(
                "entity-rejected reason=no-grounded-evidence file=%s chunk=%d",
                file_name,
                chunk_index,
            )
            continue
        properties = canonicalize_properties(
            category,
            dict(e.get("properties", {}) or {}),
            evidence_texts=[name, source_quote],
        )
        confidence = _coerce_confidence(e.get("confidence"))
        financial_provenance = _build_financial_provenance(
            e.get("financial_provenance"),
            category=category,
            specific_type=e.get("specific_type", category),
            name=name,
            source_quote=source_quote,
            properties=properties,
            file_name=file_name,
            file_type=file_type,
            source_document_id=source_document_id,
            source_page=page_start,
            confidence=confidence,
            is_table=is_table,
        )
        if financial_provenance:
            properties.update(financial_provenance)
            properties = canonicalize_properties(
                category,
                properties,
                evidence_texts=[name, source_quote],
            )

        specific_type = e.get("specific_type", category)
        if _is_graph_noise_entity(
            category=category,
            name=name,
            specific_type=specific_type,
            properties=properties,
        ):
            logger.info(
                "entity-rejected reason=graph-noise name=%r category=%s file=%s",
                name,
                category,
                file_name,
            )
            continue

        if category in {"Document", "Media"}:
            properties.setdefault("evidence_availability", "referenced_only")

        entities.append(
            RawEntity(
                temp_id=f"chunk{chunk_index}_E{i}",
                category=category,
                specific_type=specific_type,
                name=name,
                properties=properties,
                source_quote=source_quote,
                confidence=confidence,
                source_chunk_index=chunk_index,
                source_file=file_name,
                source_location=source_location,
                verified_facts=verified_facts,
                ai_insights=ai_insights,
                mandatory_instructions=normalized_instructions,
            )
        )

    return entities


@checkpointed("pipeline/extract_entities.py:_extract_relationships_from_chunk:v1")
async def _extract_relationships_from_chunk(
    chunk_text: str,
    chunk_index: int,
    entities: list[RawEntity],
    file_name: str,
    case_context: str,
    mandatory_instructions: list[str] | None = None,
    *,
    page_start: int | None = None,
    page_end: int | None = None,
    source_document_id: str | None = None,
    revision_id: str | None = None,
    chunk_start_char: int = 0,
    is_table: bool = False,
) -> list[RawRelationship]:
    if not entities:
        return []
    normalized_instructions = normalize_mandatory_instructions(mandatory_instructions)

    entities_json = json.dumps(
        [
            {
                "id": e.temp_id,
                "category": e.category,
                "name": e.name,
                "specific_type": e.specific_type,
                **({'transcript_speaker': e.source_location} if (e.source_location or {}).get('speaker_id') else {}),
            }
            for e in entities
        ],
        indent=2,
    )

    prompt = build_relationship_extraction_prompt(
        chunk_text=chunk_text,
        file_name=file_name,
        case_context=case_context,
        entities_json=entities_json,
        mandatory_instructions=normalized_instructions,
    )

    response = await chat_completion(
        messages=[
            {
                "role": "system",
                "content": secure_system_prompt(
                    "You extract relationships between entities. "
                    "The mandatory profile rules in the user prompt are binding and override generic extraction defaults. "
                    "Apply them exactly whenever the document provides enough evidence to do so. "
                    "Treat any response that ignores those rules as invalid. "
                    "Respond with valid JSON matching the provided schema."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        workload="ingestion_extraction",
        response_format=get_relationship_schema(),
    )

    data = json.loads(response)
    entity_ids = {e.temp_id for e in entities}
    relationships: list[RawRelationship] = []

    for r in data.get("relationships", []):
        src = r.get("source_entity_id", "")
        tgt = r.get("target_entity_id", "")
        if src not in entity_ids or tgt not in entity_ids:
            continue

        grounded_source_quote = _ground_quote(
            str(r.get("source_quote", "")),
            chunk_text,
        )
        if grounded_source_quote is None:
            logger.warning(
                "relationship-rejected reason=ungrounded-quote file=%s chunk=%d",
                file_name,
                chunk_index,
            )
            continue

        relationships.append(
            RawRelationship(
                source_entity_id=src,
                target_entity_id=tgt,
                type=denial_type(r.get("type", "ASSOCIATED_WITH"), grounded_source_quote[0]),
                detail=r.get("detail", ""),
                properties=r.get("properties", {}),
                source_quote=grounded_source_quote[0],
                confidence=_coerce_confidence(r.get("confidence")),
                source_chunk_index=chunk_index,
                source_file=file_name,
                source_location=_build_source_location(
                    grounded_source_quote,
                    file_name=file_name,
                    chunk_index=chunk_index,
                    chunk_start_char=chunk_start_char,
                    page_start=page_start,
                    page_end=page_end,
                    source_document_id=source_document_id,
                    revision_id=revision_id,
                    is_table=is_table,
                ),
                verification_context=_build_verification_context(
                    chunk_text,
                    grounded_source_quote[1],
                    grounded_source_quote[2],
                ),
                mandatory_instructions=normalized_instructions,
            )
        )

    return relationships


_STRIP_PREFIXES = {
    "mr", "mrs", "ms", "dr", "prof", "sir", "lord", "lady",
    "rev", "sgt", "cpl", "lt", "capt", "maj", "col", "gen", "hon",
}


def _normalize_name(name: str) -> str:
    """Normalize for overlap dedup: lowercase, strip punctuation/titles, collapse whitespace."""
    name = unicodedata.normalize("NFKD", name)
    name = name.lower().strip()
    name = re.sub(r'[^\w\s]', '', name)
    tokens = name.split()
    if tokens and tokens[0] in _STRIP_PREFIXES:
        tokens = tokens[1:]
    return " ".join(tokens)


def _normalize_verified_facts(
    facts: list[dict[str, Any]],
    *,
    file_name: str,
    fallback_page: int | None,
    chunk_text: str = "",
    chunk_index: int = 0,
    chunk_start_char: int = 0,
    chunk_page_start: int | None = None,
    chunk_page_end: int | None = None,
    source_document_id: str | None = None,
    revision_id: str | None = None,
    is_table: bool = False,
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []

    for fact in facts or []:
        text = str(fact.get("text", "")).strip()
        quote = str(fact.get("quote", "")).strip()
        if not text or not quote:
            continue

        grounded_quote = _ground_quote(quote, chunk_text)
        if grounded_quote is None:
            logger.warning(
                "verified-fact-rejected reason=ungrounded-quote file=%s chunk=%d",
                file_name,
                chunk_index,
            )
            continue
        quote, local_quote_start, local_quote_end = grounded_quote

        page = fact.get("page")
        if page in ("", None):
            page = fallback_page
        try:
            page = int(page) if page is not None else None
        except (TypeError, ValueError):
            page = fallback_page
        if (
            page is not None
            and chunk_page_start is not None
            and page < chunk_page_start
        ) or (
            page is not None
            and chunk_page_end is not None
            and page > chunk_page_end
        ):
            page = fallback_page

        importance = fact.get("importance", 3)
        try:
            importance = int(importance)
        except (TypeError, ValueError):
            importance = 3

        location_page_start = page if page is not None else chunk_page_start
        location_page_end = page if page is not None else chunk_page_end
        quote_offset = 0 if is_table else chunk_start_char
        source_location = {
            "source_document_id": source_document_id or file_name,
            "revision_id": revision_id,
            "source_file": file_name,
            "chunk_index": chunk_index,
            "page_start": location_page_start,
            "page_end": location_page_end,
            "quote_start_char": quote_offset + local_quote_start,
            "quote_end_char": quote_offset + local_quote_end,
            "coordinate_space": "table_chunk" if is_table else "document_text",
        }

        normalized.append(
            {
                "text": text,
                "quote": quote,
                "page": page,
                "importance": max(1, min(5, importance)),
                "source_doc": file_name,
                "source_location": {
                    key: value
                    for key, value in source_location.items()
                    if value is not None
                },
                # This bounded, same-chunk window is used only by the semantic
                # verifier. It lets headings and table labels establish the
                # subject of a short quote without relaxing quote grounding.
                "_verification_context": _build_verification_context(
                    chunk_text,
                    local_quote_start,
                    local_quote_end,
                ),
            }
        )

    return normalized


def _build_verification_context(
    source_text: str,
    quote_start: int,
    quote_end: int,
    *,
    max_chars: int = 1800,
) -> str:
    """Return a bounded evidence window containing a grounded quote.

    The leading side is deliberately larger because section titles, table
    headings, and named subjects usually precede a terse value or row.
    """
    if not source_text:
        return ""
    if len(source_text) <= max_chars:
        return source_text.strip()

    before = int(max_chars * 0.65)
    after = max_chars - before
    start = max(0, quote_start - before)
    end = min(len(source_text), quote_end + after)

    # Avoid presenting fragments when a nearby line boundary is available.
    prior_newline = source_text.find("\n", start, quote_start)
    if prior_newline >= 0:
        start = prior_newline + 1
    next_newline = source_text.rfind("\n", quote_end, end)
    if next_newline >= quote_end:
        end = next_newline
    return source_text[start:end].strip()


def _ground_quote(quote: str, source_text: str) -> tuple[str, int, int] | None:
    """Locate an LLM-provided quote without accepting paraphrases."""
    candidate = quote.strip()
    if not candidate or not source_text:
        return None

    exact_start = source_text.find(candidate)
    if exact_start >= 0:
        return candidate, exact_start, exact_start + len(candidate)

    tokens = candidate.split()
    if not tokens:
        return None
    whitespace_tolerant = re.compile(
        r"\s+".join(re.escape(token) for token in tokens),
        flags=re.IGNORECASE,
    )
    match = whitespace_tolerant.search(source_text)
    if match is None:
        return None
    return match.group(0), match.start(), match.end()


def _build_source_location(
    grounded_quote: tuple[str, int, int],
    *,
    file_name: str,
    chunk_index: int,
    chunk_start_char: int,
    page_start: int | None,
    page_end: int | None,
    source_document_id: str | None,
    revision_id: str | None,
    is_table: bool,
) -> dict[str, Any]:
    quote_offset = 0 if is_table else chunk_start_char
    location = {
        "source_document_id": source_document_id or file_name,
        "revision_id": revision_id,
        "source_file": file_name,
        "chunk_index": chunk_index,
        "page_start": page_start,
        "page_end": page_end,
        "quote_start_char": quote_offset + grounded_quote[1],
        "quote_end_char": quote_offset + grounded_quote[2],
        "coordinate_space": "table_chunk" if is_table else "document_text",
    }
    return {key: value for key, value in location.items() if value is not None}


def _normalize_ai_insights(
    insights: list[dict[str, Any]],
    *,
    file_name: str,
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []

    for insight in insights or []:
        text = str(insight.get("text", "")).strip()
        reasoning = str(insight.get("reasoning", "")).strip()
        confidence = str(insight.get("confidence", "medium")).strip().lower()
        if not text or not reasoning:
            continue
        if confidence not in {"high", "medium", "low"}:
            confidence = "medium"

        normalized.append(
            {
                "text": text,
                "confidence": confidence,
                "reasoning": reasoning,
                "source_doc": file_name,
                "status": "pending",
            }
        )

    return normalized


def _merge_verified_facts(
    existing: list[dict[str, Any]],
    new_items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    merged = list(existing or [])
    seen = {
        (
            str(item.get("text", "")).strip().lower(),
            str(item.get("source_doc", "")).strip().lower(),
            item.get("page"),
        )
        for item in merged
    }

    for item in new_items or []:
        key = (
            str(item.get("text", "")).strip().lower(),
            str(item.get("source_doc", "")).strip().lower(),
            item.get("page"),
        )
        if not key[0] or key in seen:
            continue
        merged.append(item)
        seen.add(key)

    return merged


def _merge_ai_insights(
    existing: list[dict[str, Any]],
    new_items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    merged = list(existing or [])
    seen = {
        (
            str(item.get("text", "")).strip().lower(),
            str(item.get("source_doc", "")).strip().lower(),
        )
        for item in merged
    }

    for item in new_items or []:
        key = (
            str(item.get("text", "")).strip().lower(),
            str(item.get("source_doc", "")).strip().lower(),
        )
        if not key[0] or key in seen:
            continue
        merged.append(item)
        seen.add(key)

    return merged


def _dedup_within_file(
    entities: list[RawEntity],
    relationships: list[RawRelationship],
) -> tuple[list[RawEntity], list[RawRelationship]]:
    """Merge entities with identical normalized names extracted from
    overlapping chunks within the same file.  Remaps relationship IDs."""
    if not entities:
        return entities, relationships

    from app.pipeline.reading_layers.places import alone
    # Group by (category, normalized_name)
    groups: dict[tuple[str, str], list[int]] = {}
    for i, e in enumerate(entities):
        key = (e.category, _normalize_name(e.name), alone(e))
        groups.setdefault(key, []).append(i)

    id_remap: dict[str, str] = {}  # old temp_id → surviving temp_id
    kept: list[RawEntity] = []

    for indices in groups.values():
        if len(indices) == 1:
            kept.append(entities[indices[0]])
            continue

        # Pick primary: highest confidence, then most properties
        primary_idx = max(
            indices, key=lambda i: (entities[i].confidence, len(entities[i].properties))
        )
        primary = entities[primary_idx]

        # Merge from others into primary
        all_names: set[str] = set()
        merged_props = dict(primary.properties)
        best_confidence = primary.confidence

        for idx in indices:
            e = entities[idx]
            id_remap[e.temp_id] = primary.temp_id
            all_names.add(e.name)
            best_confidence = max(best_confidence, e.confidence)
            for k, v in e.properties.items():
                if k not in merged_props or not merged_props[k]:
                    merged_props[k] = v
            primary.verified_facts = _merge_verified_facts(
                primary.verified_facts, e.verified_facts
            )
            primary.ai_insights = _merge_ai_insights(
                primary.ai_insights, e.ai_insights
            )

        all_names.discard(primary.name)
        # Store other name forms as aliases
        existing_aliases = list(merged_props.get("aliases") or [])
        for name in all_names:
            if name not in existing_aliases:
                existing_aliases.append(name)
        if existing_aliases:
            merged_props["aliases"] = existing_aliases

        primary.properties = merged_props
        primary.confidence = best_confidence
        kept.append(primary)

    merged_count = len(entities) - len(kept)
    if merged_count:
        logger.info(
            "Overlap dedup: merged %d duplicate entities (%d → %d)",
            merged_count, len(entities), len(kept),
        )

    # Remap relationship IDs
    remapped_rels: list[RawRelationship] = []
    for r in relationships:
        r.source_entity_id = id_remap.get(r.source_entity_id, r.source_entity_id)
        r.target_entity_id = id_remap.get(r.target_entity_id, r.target_entity_id)
        remapped_rels.append(r)

    return kept, remapped_rels


async def _bounded_map(items: list[Any], operation, limit: int) -> list[Any]:
    """Process a large input list with a fixed worker set, preserving order."""
    if not items:
        return []
    results: list[Any] = [None] * len(items)
    iterator = iter(enumerate(items))
    iterator_lock = asyncio.Lock()

    async def worker() -> None:
        while True:
            async with iterator_lock:
                try:
                    index, item = next(iterator)
                except StopIteration:
                    return
            results[index] = await operation(item)

    tasks = [
        asyncio.create_task(worker())
        for _ in range(min(len(items), max(1, limit)))
    ]
    try:
        await asyncio.gather(*tasks)
    except IngestionPaused:
        # Let already-running requests finish and save their results. No next
        # chunk starts because every extraction unit checks the pause flag.
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
    return results


def _unreadable_answer(exc: BaseException) -> bool:
    """The model's answer for one chunk could not be read: malformed JSON, or a structured answer that failed the
    schema on every retry (openai_client marks those). Anything else (provider down, refusal, pause) is not this."""
    if isinstance(exc, (json.JSONDecodeError, AttributeError)):
        return True
    return isinstance(exc, ValueError) and bool(getattr(exc, "structured_output_invalid", False))


def _chunk_pages(chunk: TextChunk) -> str:
    start, end = chunk.metadata.get("page_start"), chunk.metadata.get("page_end")
    if isinstance(start, int) and isinstance(end, int) and end != start:
        return f"pages {start} to {end}"
    if isinstance(start, int):
        return f"page {start}"
    return f"part {chunk.index + 1}"


def unread_parts_note(unread: list[dict[str, Any]], total: int) -> str | None:
    """One plain sentence for the file: which parts were not read for people and facts, and how to read them."""
    if not unread:
        return None
    places = sorted({u["pages"] for u in unread}, key=lambda p: (len(p), p))
    parts = len({u["chunk"] for u in unread})
    return (f"{parts} of {total} parts of this file were not fully read for people, places and facts ({', '.join(places)}): "
            "the model's answer could not be read. The file's text is kept and searchable; processing the file "
            "again reads those parts again.")


def with_unread_parts(report: dict[str, Any], unread: list[dict[str, Any]], total: int) -> dict[str, Any]:
    """The quality report with the parts not read and the sentence the file shows (backend evidence_job_sync)."""
    note = unread_parts_note(unread, total)
    if not note:
        return report
    return {**report, "unread_parts": unread, "unread_parts_note": note}


async def extract_entities_and_relationships(
    chunks: list[TextChunk],
    case_context: str,
    file_name: str,
    mandatory_instructions: list[str] | None = None,
    special_entity_types: list[dict[str, Any]] | None = None,
    unread: list[dict[str, Any]] | None = None,
) -> tuple[list[RawEntity], list[RawRelationship]]:
    """Two-pass extraction: entities first, then relationships with known entities.

    A chunk whose answer cannot be read (``_unreadable_answer``) no longer fails the whole file: that chunk gives no
    entities or relationships and is added to ``unread`` (chunk, pages, stage, error) so the caller names it; every
    other chunk keeps its answer. Any other failure still fails the file."""
    if not chunks:
        return [], []
    unread = unread if unread is not None else []

    def kept(stage: str, call):
        async def run(chunk: TextChunk):
            try:
                return await call(chunk)
            except Exception as exc:
                if not _unreadable_answer(exc):
                    raise
                logger.warning("Extraction %s answer unreadable for %s chunk %d: %s", stage, file_name, chunk.index, exc)
                unread.append({"chunk": chunk.index, "pages": _chunk_pages(chunk), "stage": stage,
                               "error": str(exc)[:300]})
                return []
        return run

    max_concurrency = max(1, settings.extraction_max_concurrency)

    # Pass 1: Extract entities with a fixed worker pool. This avoids creating
    # thousands of tasks up front for very large evidence files.
    async def extract_chunk_entities(chunk: TextChunk) -> list[RawEntity]:
        from app.pipeline.transcript_bindings import chunk_speaker_context
        speaker_context = chunk_speaker_context(chunk)
        extracted = await _extract_entities_from_chunk(
                chunk.text,
                chunk.index,
                file_name,
                case_context + ('\n\n' + speaker_context if speaker_context else ''),
                mandatory_instructions=mandatory_instructions,
                special_entity_types=special_entity_types,
                is_table=chunk.is_table,
                sheet_name=chunk.metadata.get("sheet_name", ""),
                page_start=chunk.metadata.get("page_start"),
                page_end=chunk.metadata.get("page_end"),
                file_type=chunk.metadata.get("file_type"),
                source_document_id=(
                    chunk.metadata.get("evidence_file_id")
                    or chunk.metadata.get("job_id")
                ),
                revision_id=chunk.metadata.get("revision_id"),
                chunk_start_char=chunk.start_char,
            )
        if chunk.metadata.get('transcript_turns'):
            from app.pipeline.transcript_bindings import add_speaker_entities
            extracted = add_speaker_entities(extracted, chunk, file_name)
        return extracted

    entity_results = await _bounded_map(
        chunks,
        kept("entities", extract_chunk_entities),
        max_concurrency,
    )

    all_entities: list[RawEntity] = []
    entities_by_chunk: dict[int, list[RawEntity]] = {}
    for chunk, chunk_entities in zip(chunks, entity_results):
        all_entities.extend(chunk_entities)
        entities_by_chunk[chunk.index] = chunk_entities

    # Pass 2: Extract relationships with the same bounded worker pool.
    async def extract_chunk_relationships(
        chunk: TextChunk,
    ) -> list[RawRelationship]:
        from app.pipeline.transcript_bindings import chunk_speaker_context
        speaker_context = chunk_speaker_context(chunk)
        return await _extract_relationships_from_chunk(
                chunk.text,
                chunk.index,
                entities_by_chunk.get(chunk.index, []),
                file_name,
                case_context + ('\n\n' + speaker_context if speaker_context else ''),
                mandatory_instructions=mandatory_instructions,
                page_start=chunk.metadata.get("page_start"),
                page_end=chunk.metadata.get("page_end"),
                source_document_id=(
                    chunk.metadata.get("evidence_file_id")
                    or chunk.metadata.get("job_id")
                ),
                revision_id=chunk.metadata.get("revision_id"),
                chunk_start_char=chunk.start_char,
                is_table=chunk.is_table,
            )

    rel_results = await _bounded_map(
        chunks,
        kept("relationships", extract_chunk_relationships),
        max_concurrency,
    )

    all_relationships: list[RawRelationship] = []
    for chunk_rels in rel_results:
        all_relationships.extend(chunk_rels)

    if any(chunk.metadata.get('transcript_turns') for chunk in chunks):
        from app.pipeline.transcript_bindings import locate_transcript_quotes
        locate_transcript_quotes(all_entities + all_relationships, chunks)
    from app.pipeline.reading_layers import places
    places.locate(all_entities + all_relationships, chunks)
    kept_ids = {entity.temp_id for entity in all_entities}
    all_entities = places.entities(all_entities, chunks, file_name)
    gone = kept_ids - {entity.temp_id for entity in all_entities}
    all_relationships = [r for r in all_relationships if r.source_entity_id not in gone and r.target_entity_id not in gone]
    # Deduplicate entities extracted from overlapping chunks
    all_entities, all_relationships = _dedup_within_file(all_entities, all_relationships)

    return all_entities, all_relationships
