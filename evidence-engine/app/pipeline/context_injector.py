"""
Context Injector

Builds enriched context strings from folder context instructions and
sibling file information for injection into entity/relationship extraction prompts.
"""

from __future__ import annotations

from typing import Any


def _format_size(size_bytes: int) -> str:
    """Format file size as human-readable string."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.0f} KB"
    else:
        return f"{size_bytes / (1024 * 1024):.1f} MB"


# Siblings listed by name in one file's prompt. Every file of a folder reads the whole list, so an uncapped list costs
# the square of the folder's size: an e-mail in a 1,500-file folder carried 119,920 characters of file list (35,560
# prompt tokens, $0.025 of a $0.033 call; 18 Dec). The rest are given as a count and a mix of types.
MAX_SIBLINGS_LISTED = 40


def _nearest(sibling_files: list[dict[str, Any]], file_name: str | None) -> list[dict[str, Any]]:
    """The MAX_SIBLINGS_LISTED siblings nearest the file by name order (a dated series lists its neighbours), in name
    order; without the file's name, the first by name."""
    ordered = sorted(sibling_files, key=lambda sf: str(sf.get("name") or "").lower())
    if len(ordered) <= MAX_SIBLINGS_LISTED:
        return ordered
    at = 0
    if file_name:
        key = file_name.lower()
        at = sum(1 for sf in ordered if str(sf.get("name") or "").lower() < key)
    start = max(0, min(at - MAX_SIBLINGS_LISTED // 2, len(ordered) - MAX_SIBLINGS_LISTED))
    return ordered[start:start + MAX_SIBLINGS_LISTED]


def _kinds(sibling_files: list[dict[str, Any]]) -> str:
    from collections import Counter
    counts = Counter(str(sf.get("mime_type") or "unknown") for sf in sibling_files)
    return ", ".join(f"{n} {mime}" for mime, n in counts.most_common(6)) + (
        f", {len(counts) - 6} other types" if len(counts) > 6 else "")


def build_enriched_context(
    folder_context: str | None,
    sibling_files: list[dict[str, Any]] | None,
    llm_profile: str,
    file_name: str | None = None,
) -> str:
    """
    Merge folder context, sibling file awareness, and LLM profile into a
    single context string suitable for the case_context parameter in
    entity/relationship extraction prompts.

    Args:
        folder_context: Merged context instructions from the folder ancestor chain.
        sibling_files: List of {name, mime_type, size} dicts for sibling files.
        llm_profile: Base LLM profile string (e.g. "fraud", "generic").

    Returns:
        Enriched context string.
    """
    parts: list[str] = []

    # Base profile
    if llm_profile:
        parts.append(f"INVESTIGATION PROFILE: {llm_profile}")

    # Folder context instructions (from ancestor chain)
    if folder_context:
        parts.append(f"FOLDER CONTEXT:\n{folder_context}")

    # Sibling file awareness
    if sibling_files:
        file_lines = []
        listed = _nearest(sibling_files, file_name)
        for sf in listed:
            name = sf.get("name", "unknown")
            mime = sf.get("mime_type", "unknown")
            size = sf.get("size", 0)
            file_lines.append(f"- {name} ({mime}, {_format_size(size)})")

        if len(listed) < len(sibling_files):
            file_lines.append(f"- and {len(sibling_files) - len(listed)} more files not listed here; all "
                              f"{len(sibling_files)} are: {_kinds(sibling_files)}")
        parts.append(
            "SIBLING FILES IN THIS FOLDER (for cross-reference awareness):\n"
            + "\n".join(file_lines)
            + f"\n\nThis file is part of a collection of {len(sibling_files)} files. "
            "Consider cross-references between these documents when extracting entities."
        )

    if not parts:
        return llm_profile or "General investigation"

    return "\n\n".join(parts)
