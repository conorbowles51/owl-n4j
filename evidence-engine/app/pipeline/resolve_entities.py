from app.services.ingestion_checkpoints import checkpointed
import asyncio
import json
import logging
import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import numpy as np

from app.config import settings
from app.pipeline.reading_layers.places import alone, named_unidentified
from app.pipeline.extract_entities import RawEntity, RawRelationship
from app.pipeline.mandatory_rules import merge_mandatory_instructions, prepend_mandatory_rules
from app.pipeline.prompt_security import secure_system_prompt
from app.pipeline.property_canonicalization import (
    canonicalize_properties,
    has_location_evidence,
    location_specificity_rank,
    promote_location_specificity,
)
from app.services.chroma_client import (
    get_or_create_collection,
    query_similar,
)
from app.ontology.schema_builder import get_resolution_schema
from app.services import neo4j_client
from app.services.graph_identity import ENTITY_LABEL_EXPRESSION
from app.services.embedding_refusal import ENTITY_DEDUP_SKIPPED, is_embedding_refusal, note_skipped
from app.services.openai_client import chat_completion, embed_texts

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).parent.parent / "prompts"

# Categories where multiple entities with the same name are legitimate
# (e.g., two "Payment to Nexus Trading Ltd" on different dates are separate)
INSTANCE_CATEGORIES = {"Transaction", "Event", "Communication"}


@dataclass
class ResolvedEntity:
    id: str
    category: str
    specific_type: str
    name: str
    aliases: list[str] = field(default_factory=list)
    properties: dict[str, Any] = field(default_factory=dict)
    source_quotes: list[str] = field(default_factory=list)
    confidence: float = 0.5
    source_files: list[str] = field(default_factory=list)
    source_locations: list[dict[str, Any]] = field(default_factory=list)
    source_claim_ids: list[str] = field(default_factory=list)
    verified_facts: list[dict[str, Any]] = field(default_factory=list)
    ai_insights: list[dict[str, Any]] = field(default_factory=list)
    mandatory_instructions: list[str] = field(default_factory=list)
    is_existing: bool = False
    summary: str = ""
    existing_summary: str = ""


@dataclass
class ResolvedRelationship:
    source_entity_id: str
    target_entity_id: str
    type: str
    detail: str = ""
    properties: dict[str, Any] = field(default_factory=dict)
    source_quotes: list[str] = field(default_factory=list)
    confidence: float = 0.5
    source_files: list[str] = field(default_factory=list)
    source_locations: list[dict[str, Any]] = field(default_factory=list)
    source_claim_ids: list[str] = field(default_factory=list)
    mandatory_instructions: list[str] = field(default_factory=list)


_MANUAL_LOCATION_FIELDS = {
    "latitude",
    "longitude",
    "location_name",
    "location_formatted",
}
_GEOCODING_STATE_FIELDS = {
    "latitude",
    "longitude",
    "location_raw",
    "location_formatted",
    "location_specificity",
    "geocoding_status",
    "geocoding_confidence",
}


def _reconcile_existing_location_state(
    entity: ResolvedEntity,
    existing_properties: dict[str, Any],
) -> None:
    """Preserve the best location level and flag safe specificity upgrades.

    A more-specific incoming address should be re-geocoded rather than paired
    with an older coarse centroid. Investigator-placed coordinates are never
    scheduled for automatic replacement.
    """
    entity.properties = canonicalize_properties(entity.category, entity.properties)
    existing = canonicalize_properties(entity.category, existing_properties)

    incoming_specificity = entity.properties.get("location_specificity")
    existing_specificity = existing.get("location_specificity")
    if incoming_specificity is None and existing_specificity is None:
        return

    manual_fields = set(existing.get("manual_fields") or [])
    manually_placed = bool(manual_fields & _MANUAL_LOCATION_FIELDS)
    incoming_rank = location_specificity_rank(incoming_specificity)
    existing_rank = location_specificity_rank(existing_specificity)

    if manually_placed or existing_rank >= incoming_rank:
        if existing_specificity is not None or manually_placed:
            entity.properties["location_specificity"] = (
                existing_specificity or "unknown"
            )
        return

    has_existing_coordinates = (
        existing.get("latitude") is not None
        and existing.get("longitude") is not None
    )
    if has_existing_coordinates:
        entity.properties["_force_regeocode"] = True
        entity.properties["_previous_geocoding_state"] = {
            key: existing.get(key)
            for key in _GEOCODING_STATE_FIELDS
            if key in existing
        }
        entity.properties["_previous_geocoding_state"][
            "location_specificity"
        ] = existing_specificity or "unknown"


# ---------------------------------------------------------------------------
# Union-Find for merge groups
# ---------------------------------------------------------------------------

class UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}
        self.rank: dict[str, int] = {}

    def find(self, x: str) -> str:
        if x not in self.parent:
            self.parent[x] = x
            self.rank[x] = 0
        if self.parent[x] != x:
            self.parent[x] = self.find(self.parent[x])
        return self.parent[x]

    def union(self, x: str, y: str) -> None:
        rx, ry = self.find(x), self.find(y)
        if rx == ry:
            return
        if self.rank[rx] < self.rank[ry]:
            rx, ry = ry, rx
        self.parent[ry] = rx
        if self.rank[rx] == self.rank[ry]:
            self.rank[rx] += 1


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

STRIP_PREFIXES = {
    "mr", "mrs", "ms", "dr", "prof", "sir", "lord", "lady",
    "rev", "sgt", "cpl", "lt", "capt", "maj", "col", "gen", "hon",
}


def _normalize(name: str) -> str:
    """Normalize name for blocking: lowercase, strip punctuation, strip
    titles/honorifics, collapse whitespace."""
    name = unicodedata.normalize("NFKD", name)
    name = name.lower().strip()
    name = re.sub(r'[^\w\s]', '', name)  # strip all punctuation
    tokens = name.split()
    if tokens and tokens[0] in STRIP_PREFIXES:
        tokens = tokens[1:]
    return " ".join(tokens)


def _token_overlap(a: str, b: str) -> float:
    ta = set(_normalize(a).split())
    tb = set(_normalize(b).split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / min(len(ta), len(tb))


def _parse_json_list(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return [item for item in parsed if isinstance(item, dict)]
        except json.JSONDecodeError:
            return []
    return []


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


def _merge_source_locations(
    existing: list[dict[str, Any]],
    new_items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    merged = [dict(item) for item in (existing or []) if isinstance(item, dict)]
    seen = {json.dumps(item, sort_keys=True, default=str) for item in merged}
    for item in new_items or []:
        if not isinstance(item, dict):
            continue
        marker = json.dumps(item, sort_keys=True, default=str)
        if marker in seen:
            continue
        merged.append(dict(item))
        seen.add(marker)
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


# ---------------------------------------------------------------------------
# Phase 1 — Blocking
# ---------------------------------------------------------------------------

def _instance_props_match(a: RawEntity, b: RawEntity) -> bool:
    """For instance categories (Transaction, Event, Communication), check if
    entities share enough properties to be considered duplicates.
    Returns True if they likely represent the same instance."""
    pa, pb = a.properties, b.properties
    # Must share the same date if both have one
    date_a = pa.get("date", "")
    date_b = pb.get("date", "")
    if date_a and date_b and date_a != date_b:
        return False
    # For transactions, must share amount if both have one
    amount_a = pa.get("amount", "")
    amount_b = pb.get("amount", "")
    if amount_a and amount_b and str(amount_a) != str(amount_b):
        return False
    # At least one overlapping property required
    return bool(date_a and date_b) or bool(amount_a and amount_b)


def _blocking_candidates(entities: list[RawEntity]) -> list[tuple[int, int]]:
    by_cat: dict[str, list[int]] = {}
    for i, e in enumerate(entities):
        by_cat.setdefault(e.category, []).append(i)

    candidates: set[tuple[int, int]] = set()

    for cat, indices in by_cat.items():
        is_instance = cat in INSTANCE_CATEGORIES

        # Index by normalized name
        name_map: dict[str, list[int]] = {}
        for idx in indices:
            norm = _normalize(entities[idx].name)
            name_map.setdefault(norm, []).append(idx)

        # Exact name matches
        for group in name_map.values():
            for i in range(len(group)):
                for j in range(i + 1, len(group)):
                    pair = (min(group[i], group[j]), max(group[i], group[j]))
                    if is_instance and not _instance_props_match(entities[group[i]], entities[group[j]]):
                        continue
                    candidates.add(pair)

        # Token overlap ≥ 75 %
        norms = list(name_map.keys())
        for i in range(len(norms)):
            for j in range(i + 1, len(norms)):
                tokens_i = len(norms[i].split())
                tokens_j = len(norms[j].split())
                if tokens_i < 2 or tokens_j < 2:
                    continue
                if _token_overlap(norms[i], norms[j]) >= 0.75:
                    for a in name_map[norms[i]]:
                        for b in name_map[norms[j]]:
                            pair = (min(a, b), max(a, b))
                            if is_instance and not _instance_props_match(entities[a], entities[b]):
                                continue
                            candidates.add(pair)

        # Fuzzy string matching (identity categories only — skip transactions/events)
        if not is_instance:
            for i in range(len(norms)):
                for j in range(i + 1, len(norms)):
                    if any(
                        (min(a, b), max(a, b)) in candidates
                        for a in name_map[norms[i]] for b in name_map[norms[j]]
                    ):
                        continue
                    ratio = SequenceMatcher(None, norms[i], norms[j]).ratio()
                    if ratio >= 0.85:
                        for a in name_map[norms[i]]:
                            for b in name_map[norms[j]]:
                                candidates.add((min(a, b), max(a, b)))

        # Alias ↔ name matches
        alias_map: dict[str, list[int]] = {}
        for idx in indices:
            for alias in entities[idx].properties.get("aliases", []) or []:
                alias_map.setdefault(_normalize(str(alias)), []).append(idx)

        for norm, alias_indices in alias_map.items():
            if norm in name_map:
                for ai in alias_indices:
                    for ni in name_map[norm]:
                        if ai != ni:
                            pair = (min(ai, ni), max(ai, ni))
                            if is_instance and not _instance_props_match(entities[ai], entities[ni]):
                                continue
                            candidates.add(pair)

    return sorted(candidates)


# ---------------------------------------------------------------------------
# Phase 2 — Embedding similarity
# ---------------------------------------------------------------------------

async def _embedding_candidates(
    entities: list[RawEntity],
    existing: set[tuple[int, int]],
) -> list[tuple[int, int]]:
    by_cat: dict[str, list[int]] = {}
    for i, e in enumerate(entities):
        by_cat.setdefault(e.category, []).append(i)

    new_pairs: set[tuple[int, int]] = set()

    for indices in by_cat.values():
        if len(indices) < 2:
            continue

        texts = []
        for idx in indices:
            e = entities[idx]
            desc = f"{e.category}: {e.name}"
            aliases = [str(a) for a in (e.properties.get("aliases") or []) if a]
            if aliases:
                desc += f" (aka: {', '.join(aliases)})"
            if e.properties.get("description"):
                desc += f" — {e.properties['description']}"
            texts.append(desc)

        try:
            embeddings = await embed_texts(texts)
        except Exception as exc:
            if not is_embedding_refusal(exc):
                raise
            # Name matching (Phase 1) still ran; only meaning-based candidates are lost.
            logger.warning("Entity dedup continues without embeddings: %s", exc)
            note_skipped(ENTITY_DEDUP_SKIPPED)
            break

        # text-embedding-3-small returns L2-normalised vectors, so the dot
        # product equals cosine similarity and 1 - sim equals the cosine
        # distance Chroma's "hnsw:space=cosine" used to return. Doing this in
        # NumPy avoids the per-job ephemeral Chroma collection that leaked
        # file descriptors and orphaned segment dirs on disk.
        emb = np.asarray(embeddings, dtype=np.float32)
        dists = 1.0 - emb @ emb.T

        k = min(4, len(indices))
        topk = np.argpartition(dists, kth=k - 1, axis=1)[:, :k]

        for row, idx in enumerate(indices):
            for col_idx in topk[row]:
                neighbour = indices[int(col_idx)]
                if neighbour == idx:
                    continue
                if float(dists[row, int(col_idx)]) >= 0.35:
                    continue
                pair = (min(idx, neighbour), max(idx, neighbour))
                if pair not in existing:
                    new_pairs.add(pair)

    return sorted(new_pairs)


# ---------------------------------------------------------------------------
# Phase 3 — LLM confirmation
# ---------------------------------------------------------------------------

async def _llm_confirm(
    entities: list[RawEntity],
    pairs: list[tuple[int, int]],
) -> list[tuple[int, int]]:
    if not pairs:
        return []

    template = (PROMPTS_DIR / "entity_resolution.txt").read_text(encoding="utf-8")
    confirmed: list[tuple[int, int]] = []
    batch_size = 20

    for i in range(0, len(pairs), batch_size):
        batch = pairs[i : i + batch_size]
        pairs_json = json.dumps(
            [
                {
                    "pair_index": j,
                    "entity_a": {
                        "id": entities[a].temp_id,
                        "category": entities[a].category,
                        "name": entities[a].name,
                        "specific_type": entities[a].specific_type,
                        "properties": entities[a].properties,
                        "mandatory_instructions": entities[a].mandatory_instructions,
                        "source_file": entities[a].source_file,
                        "source_quote": entities[a].source_quote[:500] if entities[a].source_quote else "",
                        "verified_facts": [f["text"] for f in entities[a].verified_facts[:3] if f.get("text")],
                    },
                    "entity_b": {
                        "id": entities[b].temp_id,
                        "category": entities[b].category,
                        "name": entities[b].name,
                        "specific_type": entities[b].specific_type,
                        "properties": entities[b].properties,
                        "mandatory_instructions": entities[b].mandatory_instructions,
                        "source_file": entities[b].source_file,
                        "source_quote": entities[b].source_quote[:500] if entities[b].source_quote else "",
                        "verified_facts": [f["text"] for f in entities[b].verified_facts[:3] if f.get("text")],
                    },
                }
                for j, (a, b) in enumerate(batch)
            ],
            indent=2,
        )

        prompt = prepend_mandatory_rules(
            template.format(pairs_json=pairs_json),
            merge_mandatory_instructions(
                *[
                    merge_mandatory_instructions(
                        entities[a].mandatory_instructions,
                        entities[b].mandatory_instructions,
                    )
                    for a, b in batch
                ]
            ),
            title="MANDATORY PROFILE RULES FOR ENTITY RESOLUTION",
        )
        response = await chat_completion(
            messages=[
                {
                    "role": "system",
                    "content": secure_system_prompt(
                        "You are an entity resolution expert. "
                        "Mandatory profile rules in the user prompt are binding. "
                        "Do not merge entities in a way that erases rule-compliant names, types, or distinctions. "
                        "Respond with valid JSON matching the provided schema."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            workload="ingestion_resolution",
            response_format=get_resolution_schema(),
        )

        data = json.loads(response)
        for d in data.get("decisions", []):
            idx = d.get("pair_index", -1)
            if 0 <= idx < len(batch) and d.get("decision") == "MERGE":
                merge_confidence = d.get("confidence", 0.0)
                if merge_confidence >= settings.merge_confidence_threshold:
                    confirmed.append(batch[idx])
                else:
                    a, b = batch[idx]
                    logger.info(
                        "Low-confidence merge rejected (%.2f): '%s' ↔ '%s' — %s",
                        merge_confidence,
                        entities[a].name,
                        entities[b].name,
                        d.get("reasoning", ""),
                    )

    return confirmed


# ---------------------------------------------------------------------------
# Merge execution
# ---------------------------------------------------------------------------

def _apply_merges(
    entities: list[RawEntity],
    merge_pairs: list[tuple[int, int]],
) -> tuple[list[ResolvedEntity], dict[str, str]]:
    uf = UnionFind()
    for e in entities:
        uf.find(e.temp_id)
    for a, b in merge_pairs:
        if alone(entities[a]) or alone(entities[b]):
            continue
        uf.union(entities[a].temp_id, entities[b].temp_id)

    groups: dict[str, list[int]] = {}
    for i, e in enumerate(entities):
        groups.setdefault(uf.find(e.temp_id), []).append(i)

    resolved: list[ResolvedEntity] = []
    id_map: dict[str, str] = {}

    for indices in groups.values():
        final_id = alone(entities[indices[0]]) or str(uuid.uuid4())
        primary_idx = max(
            indices, key=lambda i: (entities[i].confidence, len(entities[i].properties))
        )
        primary = entities[primary_idx]

        all_names: set[str] = set()
        all_quotes: list[str] = []
        all_files: set[str] = set()
        merged_props = dict(primary.properties)
        merged_facts: list[dict[str, Any]] = []
        merged_insights: list[dict[str, Any]] = []
        merged_locations: list[dict[str, Any]] = []
        all_claim_ids: set[str] = set()

        for idx in indices:
            e = entities[idx]
            id_map[e.temp_id] = final_id
            all_names.add(e.name)
            all_quotes.append(e.source_quote)
            all_files.add(e.source_file)
            for fact in e.verified_facts:
                fact_location = fact.get("source_location")
                if not isinstance(fact_location, dict):
                    fact_location = {}
                all_files.add(
                    str(
                        fact.get("source_doc")
                        or fact_location.get("source_file")
                        or ""
                    )
                )
            merged_facts = _merge_verified_facts(merged_facts, e.verified_facts)
            merged_insights = _merge_ai_insights(merged_insights, e.ai_insights)
            if e.source_location:
                merged_locations = _merge_source_locations(
                    merged_locations,
                    [{**e.source_location, "quote": e.source_quote}],
                )
            all_claim_ids.update(e.source_claim_ids)
            for k, v in e.properties.items():
                if k not in merged_props or not merged_props[k]:
                    merged_props[k] = v
            for alias in e.properties.get("aliases", []) or []:
                all_names.add(str(alias))

        promote_location_specificity(
            merged_props,
            *(entities[idx].properties for idx in indices),
        )

        all_names.discard(primary.name)

        resolved.append(
            ResolvedEntity(
                id=final_id,
                category=primary.category,
                specific_type=primary.specific_type,
                name=primary.name,
                aliases=sorted(all_names),
                properties=merged_props,
                source_quotes=[q for q in all_quotes if q],
                confidence=max(entities[i].confidence for i in indices),
                source_files=sorted(source_file for source_file in all_files if source_file),
                source_locations=merged_locations,
                source_claim_ids=sorted(all_claim_ids),
                verified_facts=merged_facts,
                ai_insights=merged_insights,
                mandatory_instructions=merge_mandatory_instructions(
                    *[entities[i].mandatory_instructions for i in indices]
                ),
            )
        )

    return resolved, id_map


def coalesce_resolved_entities_by_id(
    entities: list[ResolvedEntity],
) -> list[ResolvedEntity]:
    """Merge resolved entities that now point at the same canonical ID."""
    by_id: dict[str, ResolvedEntity] = {}

    for entity in entities:
        existing = by_id.get(entity.id)
        if existing is None:
            by_id[entity.id] = entity
            continue

        if entity.name and entity.name != existing.name and entity.name not in existing.aliases:
            existing.aliases.append(entity.name)
        if not existing.name and entity.name:
            existing.name = entity.name

        existing.aliases = sorted(set(existing.aliases) | set(entity.aliases))
        existing.source_files = sorted(set(existing.source_files) | set(entity.source_files))

        seen_quotes = set(existing.source_quotes)
        existing.source_quotes.extend(
            quote for quote in entity.source_quotes if quote and quote not in seen_quotes
        )

        existing.verified_facts = _merge_verified_facts(
            existing.verified_facts,
            entity.verified_facts,
        )
        existing.source_locations = _merge_source_locations(
            existing.source_locations,
            entity.source_locations,
        )
        existing.source_claim_ids = sorted(
            set(existing.source_claim_ids) | set(entity.source_claim_ids)
        )
        existing.ai_insights = _merge_ai_insights(
            existing.ai_insights,
            entity.ai_insights,
        )
        existing.mandatory_instructions = merge_mandatory_instructions(
            existing.mandatory_instructions,
            entity.mandatory_instructions,
        )

        existing.confidence = max(existing.confidence, entity.confidence)
        existing.is_existing = existing.is_existing or entity.is_existing

        if not existing.specific_type and entity.specific_type:
            existing.specific_type = entity.specific_type

        for key, value in entity.properties.items():
            if not value:
                continue
            current = existing.properties.get(key)
            if not current:
                existing.properties[key] = value
            elif key in {"description", "role"} and isinstance(current, str) and isinstance(value, str):
                if len(value) > len(current):
                    existing.properties[key] = value

        promote_location_specificity(existing.properties, entity.properties)

        if entity.summary and (
            not existing.summary or len(entity.summary) > len(existing.summary)
        ):
            existing.summary = entity.summary
        if entity.existing_summary and not existing.existing_summary:
            existing.existing_summary = entity.existing_summary

    return list(by_id.values())


# ---------------------------------------------------------------------------
# Cross-job deduplication
# ---------------------------------------------------------------------------

async def _cross_job_dedup(
    entities: list[ResolvedEntity],
    case_id: str,
) -> dict[str, str]:
    """Returns mapping of new-entity-id → existing-entity-id for confirmed merges."""
    def load_existing_entities():
        collection = get_or_create_collection("entities")
        if collection.count() == 0:
            return collection, {}
        return collection, collection.get(
            where={"case_id": case_id},
            include=["metadatas"],
        )

    try:
        col, all_existing = await asyncio.to_thread(load_existing_entities)
        if not all_existing:
            return {}
    except Exception:
        return {}

    merge_map: dict[str, str] = {}

    # Build a name/alias index of existing entities for candidate generation
    existing_by_norm: dict[tuple[str, str], str] = {}
    unidentified: set[str] = set()  # people followed through a video: never joined to anyone by the machine
    if all_existing and all_existing["ids"]:
        for eid, meta in zip(
            all_existing["ids"], all_existing["metadatas"] or [{}] * len(all_existing["ids"])
        ):
            meta = meta or {}
            cat = meta.get("category", "")
            if named_unidentified(meta.get("name")):
                unidentified.add(eid)
                continue
            if cat in INSTANCE_CATEGORIES:
                continue
            key = (cat, _normalize(meta.get("name", "")))
            if key not in existing_by_norm:
                existing_by_norm[key] = eid
            aliases_str = meta.get("aliases", "")
            if aliases_str:
                for alias in aliases_str.split(","):
                    alias = alias.strip()
                    if alias:
                        alias_key = (cat, _normalize(alias))
                        if alias_key not in existing_by_norm:
                            existing_by_norm[alias_key] = eid

    # ---------------------------------------------------------------
    # Phase A: Name matching → collect as LLM candidates (not auto-merge)
    # ---------------------------------------------------------------
    remaining = list(entities)
    remaining_index = {e.id: i for i, e in enumerate(remaining)}
    candidate_pairs: list[tuple[int, str]] = []  # (remaining_idx, existing_id)
    name_matched: set[str] = set()

    for entity in entities:
        if entity.category in INSTANCE_CATEGORIES:
            continue
        matched_existing_id = None
        key = (entity.category, _normalize(entity.name))
        if key in existing_by_norm:
            matched_existing_id = existing_by_norm[key]
        else:
            for alias in entity.aliases:
                alias_key = (entity.category, _normalize(alias))
                if alias_key in existing_by_norm:
                    matched_existing_id = existing_by_norm[alias_key]
                    break

        if matched_existing_id and entity.id in remaining_index:
            candidate_pairs.append((remaining_index[entity.id], matched_existing_id))
            name_matched.add(entity.id)
            logger.info(
                "Cross-job name match candidate: '%s' ↔ existing %s (will confirm via LLM)",
                entity.name, matched_existing_id,
            )

    # ---------------------------------------------------------------
    # Phase B: Embedding similarity (for entities not already candidates)
    # ---------------------------------------------------------------
    non_matched = [e for e in remaining if e.id not in name_matched]
    if non_matched:
        texts = []
        for e in non_matched:
            desc = f"{e.category}: {e.name}"
            if e.properties.get("description"):
                desc += f" — {e.properties['description']}"
            texts.append(desc)

        try:
            embeddings = await embed_texts(texts)
        except Exception as exc:
            if not is_embedding_refusal(exc):
                raise
            # Name matches above still stand; only meaning-based candidates are lost.
            logger.warning("Cross-job dedup continues without embeddings: %s", exc)
            note_skipped(ENTITY_DEDUP_SKIPPED)
            embeddings = []

        for k, (emb, entity) in enumerate(zip(embeddings, non_matched)):
            results = await asyncio.to_thread(
                query_similar,
                col,
                query_embeddings=[emb],
                n_results=5,
                where={"$and": [{"case_id": case_id}, {"category": entity.category}]},
            )
            if not results or not results.get("ids") or not results["ids"][0]:
                continue
            for existing_id, dist in zip(
                results["ids"][0], results.get("distances", [[]])[0]
            ):
                if dist < 0.30 and existing_id not in unidentified:
                    idx = remaining_index.get(entity.id)
                    if idx is not None:
                        candidate_pairs.append((idx, existing_id))

    if not candidate_pairs:
        return merge_map

    # Fetch existing entity properties for LLM confirmation (Neo4j first, ChromaDB fallback)
    existing_ids = list({eid for _, eid in candidate_pairs})
    existing_map: dict[str, dict] = {}

    if existing_ids:
        try:
            neo4j_data = await neo4j_client.execute_query(
                f"UNWIND $ids AS eid MATCH (n:{ENTITY_LABEL_EXPRESSION} {{id: eid, case_id: $case_id}}) "
                "RETURN n.id AS id, labels(n) AS labels, n.name AS name, "
                "n.specific_type AS specific_type, n.description AS description, "
                "n.role AS role, n.aliases AS aliases, "
                "n.confidence AS confidence, n.verified_facts AS verified_facts",
                {"ids": existing_ids, "case_id": case_id},
            )
            for record in neo4j_data or []:
                eid = record["id"]
                # Extract category from Neo4j labels
                labels = record.get("labels") or []
                cat = ""
                for lbl in labels:
                    if lbl not in ("_Entity",):
                        cat = lbl
                        break
                props = {}
                for k in ("description", "role"):
                    if record.get(k):
                        props[k] = record[k]
                existing_map[eid] = {
                    "id": eid,
                    "category": cat,
                    "name": record.get("name", ""),
                    "specific_type": record.get("specific_type", ""),
                    "properties": props,
                }
                if record.get("aliases"):
                    existing_map[eid]["aliases"] = record["aliases"]
                all_facts = _parse_json_list(record.get("verified_facts"))
                existing_map[eid]["verified_facts"] = [
                    f["text"] for f in all_facts[:3] if f.get("text")
                ]
        except Exception:
            logger.warning("Neo4j fetch failed for cross-job LLM context, falling back to ChromaDB")

        # Fallback: fill in any missing entities from ChromaDB
        missing_ids = [eid for eid in existing_ids if eid not in existing_map]
        if missing_ids:
            chroma_data = await asyncio.to_thread(
                col.get,
                ids=missing_ids,
                include=["documents", "metadatas"],
            )
            if chroma_data and chroma_data["ids"]:
                for eid, doc, meta in zip(
                    chroma_data["ids"],
                    chroma_data.get("documents") or [""] * len(chroma_data["ids"]),
                    chroma_data.get("metadatas") or [{}] * len(chroma_data["ids"]),
                ):
                    existing_map[eid] = {
                        "id": eid,
                        "name": (meta or {}).get("name", ""),
                        "category": (meta or {}).get("category", ""),
                        "document": doc,
                    }

    # LLM confirmation
    template = (PROMPTS_DIR / "entity_resolution.txt").read_text(encoding="utf-8")
    batch_size = 20

    for i in range(0, len(candidate_pairs), batch_size):
        batch = candidate_pairs[i : i + batch_size]
        pairs_json = json.dumps(
            [
                {
                    "pair_index": j,
                    "entity_a": {
                        "id": remaining[new_idx].id,
                        "category": remaining[new_idx].category,
                        "name": remaining[new_idx].name,
                        "specific_type": remaining[new_idx].specific_type,
                        "properties": remaining[new_idx].properties,
                        "mandatory_instructions": remaining[new_idx].mandatory_instructions,
                        "source_files": remaining[new_idx].source_files,
                        "source_quotes": [q[:500] for q in remaining[new_idx].source_quotes[:2] if q],
                        "verified_facts": [f["text"] for f in remaining[new_idx].verified_facts[:3] if f.get("text")],
                    },
                    "entity_b": existing_map.get(existing_id, {"id": existing_id}),
                }
                for j, (new_idx, existing_id) in enumerate(batch)
            ],
            indent=2,
        )
        prompt = prepend_mandatory_rules(
            template.format(pairs_json=pairs_json),
            merge_mandatory_instructions(
                *[remaining[new_idx].mandatory_instructions for new_idx, _ in batch]
            ),
            title="MANDATORY PROFILE RULES FOR ENTITY RESOLUTION",
        )
        response = await chat_completion(
            messages=[
                {
                    "role": "system",
                    "content": secure_system_prompt(
                        "You are an entity resolution expert. "
                        "Mandatory profile rules in the user prompt are binding. "
                        "Do not merge entities in a way that erases rule-compliant names, types, or distinctions. "
                        "Respond with valid JSON matching the provided schema."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            workload="ingestion_resolution",
            response_format=get_resolution_schema(),
        )
        data = json.loads(response)
        for d in data.get("decisions", []):
            idx = d.get("pair_index", -1)
            if 0 <= idx < len(batch) and d.get("decision") == "MERGE":
                merge_confidence = d.get("confidence", 0.0)
                new_idx, existing_id = batch[idx]
                entity_id = remaining[new_idx].id
                if merge_confidence < settings.merge_confidence_threshold:
                    logger.info(
                        "Low-confidence cross-job merge rejected (%.2f): '%s' ↔ existing %s — %s",
                        merge_confidence,
                        remaining[new_idx].name,
                        existing_id,
                        d.get("reasoning", ""),
                    )
                    continue
                if entity_id not in merge_map:
                    merge_map[entity_id] = existing_id

    return merge_map


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

@checkpointed("pipeline/resolve_entities.py:resolve_entities:v1")
async def resolve_entities(
    raw_entities: list[RawEntity],
    raw_relationships: list[RawRelationship],
    case_id: str,
    retired_claims: list[dict] | None = None,
) -> tuple[list[ResolvedEntity], list[ResolvedRelationship]]:
    if not raw_entities:
        return [], []

    # Phase 1: Blocking
    blocking_pairs = _blocking_candidates(raw_entities)
    logger.info(
        "Phase 1 blocking: %d candidate pairs from %d entities",
        len(blocking_pairs), len(raw_entities),
    )
    for a, b in blocking_pairs:
        logger.info(
            "  Blocking pair: '%s' [%s] ↔ '%s' [%s]",
            raw_entities[a].name, raw_entities[a].category,
            raw_entities[b].name, raw_entities[b].category,
        )

    # Phase 2: Embedding similarity
    embedding_pairs = await _embedding_candidates(raw_entities, set(blocking_pairs))
    logger.info("Phase 2 embedding: %d additional candidate pairs", len(embedding_pairs))
    for a, b in embedding_pairs:
        logger.info(
            "  Embedding pair: '%s' [%s] ↔ '%s' [%s]",
            raw_entities[a].name, raw_entities[a].category,
            raw_entities[b].name, raw_entities[b].category,
        )

    all_candidates = [(a, b) for a, b in blocking_pairs + embedding_pairs
        if not alone(raw_entities[a]) and not alone(raw_entities[b])]

    # Phase 3: LLM confirmation
    merge_pairs = await _llm_confirm(raw_entities, all_candidates)
    logger.info("Phase 3 LLM confirmed: %d merge pairs", len(merge_pairs))
    for a, b in merge_pairs:
        logger.info(
            "  LLM merge: '%s' [%s] ↔ '%s' [%s]",
            raw_entities[a].name, raw_entities[a].category,
            raw_entities[b].name, raw_entities[b].category,
        )

    # Apply intra-file merges
    resolved_entities, id_map = _apply_merges(raw_entities, merge_pairs)
    logger.info(
        "After merges: %d raw → %d resolved entities",
        len(raw_entities), len(resolved_entities),
    )

    # Cross-job dedup
    explicit_ids = {e.id for e in resolved_entities if e.properties.get('_transcript_entity_id')}
    cross_merges = await _cross_job_dedup([e for e in resolved_entities if not alone(e)], case_id)
    cross_merges.update({entity_id: entity_id for entity_id in explicit_ids})

    # Apply cross-job merges — fetch existing entity properties and merge
    for entity in resolved_entities:
        if entity.id in cross_merges:
            old_id = entity.id
            entity.id = cross_merges[old_id]
            entity.is_existing = True

            # Merge properties from the existing Neo4j node
            existing_props = await neo4j_client.execute_query(
                f"MATCH (n:{'Person' if entity.id in explicit_ids else ENTITY_LABEL_EXPRESSION} {{id: $id, case_id: $case_id}}) WHERE NOT n:RecycleBin RETURN properties(n) AS props",
                {"id": entity.id, "case_id": case_id},
            )
            if existing_props:
                props = existing_props[0]["props"]
                if retired_claims:
                    from app.pipeline.transcript_replacement import prune_existing
                    props = await prune_existing(props, retired_claims)
                if entity.id in explicit_ids:
                    entity.name = props.get('name') or entity.name
                _reconcile_existing_location_state(entity, props)

                # List properties: accumulate
                existing_aliases = set(props.get("aliases", []) or [])
                entity.aliases = sorted(set(entity.aliases) | existing_aliases)
                existing_files = set(props.get("source_files", []) or [])
                entity.source_files = sorted(set(entity.source_files) | existing_files)
                existing_quotes = props.get("source_quotes", []) or []
                new_quotes = [q for q in entity.source_quotes if q not in existing_quotes]
                entity.source_quotes = existing_quotes + new_quotes
                entity.source_locations = _merge_source_locations(
                    _parse_json_list(props.get("source_locations")),
                    entity.source_locations,
                )
                entity.source_claim_ids = sorted(
                    set(props.get("source_claim_ids", []) or [])
                    | set(entity.source_claim_ids)
                )
                entity.verified_facts = _merge_verified_facts(
                    _parse_json_list(props.get("verified_facts")),
                    entity.verified_facts,
                )
                entity.ai_insights = _merge_ai_insights(
                    _parse_json_list(props.get("ai_insights")),
                    entity.ai_insights,
                )

                # Store existing summary for merge in generate_summaries
                entity.existing_summary = props.get("summary", "") or ""

                # Scalar properties: prefer richer/longer existing values
                existing_desc = props.get("description", "") or ""
                current_desc = entity.properties.get("description", "") or ""
                if existing_desc and len(existing_desc) > len(current_desc):
                    entity.properties["description"] = existing_desc

                existing_role = props.get("role", "") or ""
                current_role = entity.properties.get("role", "") or ""
                if existing_role and (not current_role or len(existing_role) > len(current_role)):
                    entity.properties["role"] = existing_role

                # specific_type: prefer existing (first extraction has best context)
                existing_st = props.get("specific_type", "") or ""
                if existing_st and not entity.specific_type:
                    entity.specific_type = existing_st

                # confidence: prefer higher
                existing_conf = props.get("confidence")
                if existing_conf is not None and existing_conf > entity.confidence:
                    entity.confidence = existing_conf

                # Other scalars: fill blanks from existing
                SKIP_KEYS = {
                    "id", "key", "case_id", "name", "aliases", "source_files",
                    "source_quotes", "summary", "job_id", "description",
                    "role", "specific_type", "confidence",
                    "source_locations", "source_claim_ids", "verified_facts", "ai_insights", "manual_fields",
                }
                for k, v in props.items():
                    if k not in SKIP_KEYS and v and k not in entity.properties:
                        entity.properties[k] = v

            elif entity.id in explicit_ids:
                raise ValueError('A selected transcript person is no longer available in this case')

    # Chain id_map through cross-job merges
    for temp_id in id_map:
        if id_map[temp_id] in cross_merges:
            id_map[temp_id] = cross_merges[id_map[temp_id]]

    resolved_entities = coalesce_resolved_entities_by_id(resolved_entities)

    # Remap relationships
    resolved_relationships: list[ResolvedRelationship] = []
    for r in raw_relationships:
        src = id_map.get(r.source_entity_id)
        tgt = id_map.get(r.target_entity_id)
        if src and tgt:
            resolved_relationships.append(
                ResolvedRelationship(
                    source_entity_id=src,
                    target_entity_id=tgt,
                    type=r.type,
                    detail=r.detail,
                    properties=r.properties,
                    source_quotes=[r.source_quote] if r.source_quote else [],
                    confidence=r.confidence,
                    source_files=[r.source_file] if r.source_file else [],
                    source_locations=(
                        [{**r.source_location, "quote": r.source_quote}]
                        if r.source_location
                        else []
                    ),
                    source_claim_ids=list(r.source_claim_ids),
                    mandatory_instructions=r.mandatory_instructions,
                )
            )

    # Confidence filtering
    resolved_entities, resolved_relationships = _filter_by_confidence(
        resolved_entities, resolved_relationships
    )

    return resolved_entities, resolved_relationships


def _filter_by_confidence(
    entities: list[ResolvedEntity],
    relationships: list[ResolvedRelationship],
) -> tuple[list[ResolvedEntity], list[ResolvedRelationship]]:
    entity_threshold = settings.entity_confidence_threshold
    rel_threshold = settings.relationship_confidence_threshold

    kept_entities = [
        e
        for e in entities
        if e.confidence >= entity_threshold
        or has_location_evidence(e.category, e.name, e.properties)
    ]
    kept_ids = {e.id for e in kept_entities}

    kept_rels = [
        r for r in relationships
        if r.confidence >= rel_threshold
        and r.source_entity_id in kept_ids
        and r.target_entity_id in kept_ids
    ]

    dropped_e = len(entities) - len(kept_entities)
    dropped_r = len(relationships) - len(kept_rels)
    if dropped_e or dropped_r:
        logger.info(
            "Confidence filter: dropped %d entities (<%s) and %d relationships (<%s or orphaned)",
            dropped_e, entity_threshold, dropped_r, rel_threshold,
        )

    return kept_entities, kept_rels
