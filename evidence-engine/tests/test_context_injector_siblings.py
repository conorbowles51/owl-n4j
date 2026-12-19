"""One file's prompt lists at most MAX_SIBLINGS_LISTED of its folder's files, nearest its own name, and counts the
rest (18 Dec: a 1,500-file folder put 119,920 characters of file list into every file's prompt)."""
from app.pipeline.context_injector import MAX_SIBLINGS_LISTED, build_enriched_context


def folder(n):
    return [{"name": f"mail-{i:04d}.eml", "mime_type": "message/rfc822" if i % 3 else "application/pdf", "size": 2048}
            for i in range(n)]


def test_a_large_folder_lists_the_files_nearest_this_one_and_counts_the_rest():
    text = build_enriched_context(None, folder(1500), "generic", "mail-0750.eml")
    listed = [line for line in text.splitlines() if line.startswith("- mail-")]
    assert len(listed) == MAX_SIBLINGS_LISTED
    assert "- mail-0749.eml" in text and "- mail-0751.eml" in text and "- mail-0001.eml" not in text
    assert "and 1460 more files not listed here; all 1500 are: 1000 message/rfc822, 500 application/pdf" in text
    assert "collection of 1500 files" in text
    assert len(text) < 4000


def test_a_small_folder_lists_every_file():
    text = build_enriched_context(None, folder(12), "generic", "mail-0003.eml")
    assert sum(1 for line in text.splitlines() if line.startswith("- mail-")) == 12
    assert "more files not listed" not in text
