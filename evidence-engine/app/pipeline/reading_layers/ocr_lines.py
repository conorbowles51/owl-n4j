"""Printed lines with their boxes, read by Tesseract, and the values printed in them."""
from __future__ import annotations

from typing import Any

from app.config import settings
from app.pipeline.reading_layers.media_facts import program_version
from app.utils.text_sanitize import sanitize_text
from services.readings.parsed_values import parse
from services.readings.reading_format import clean_box, producer

PSM_SPARSE = 11     # find text anywhere, in no set order: photos, screenshots, video frames
ENLARGE_TO = 1800   # Tesseract misreads letters under about 20 pixels high (a dotted 0 as 8): small pictures are doubled
LOWEST = 0.30       # surer than this, or it is texture read as letters


def ocr_producer(**more: Any) -> dict[str, Any]:
    return producer("program", "tesseract", version=program_version("tesseract"),
                    settings={"psm": PSM_SPARSE, "language": settings.tesseract_lang, "lowest_confidence": LOWEST, **more})


def _join(pieces: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pieces Tesseract found apart on one printed line, joined: a date and the clock beside it, a label and the amount
    at the far side of a receipt. Pieces far apart are joined only when the right-hand one is a value."""
    lines: list[dict[str, Any]] = []
    for piece in sorted(pieces, key=lambda p: (p["top"], p["left"])):
        for line in lines:
            height = min(line["bottom"] - line["top"], piece["bottom"] - piece["top"])
            overlap = min(line["bottom"], piece["bottom"]) - max(line["top"], piece["top"])
            if overlap < 0.6 * height:
                continue
            first, second = (line, piece) if line["left"] <= piece["left"] else (piece, line)
            gap = second["left"] - first["right"]
            if gap < -height or (gap > 4 * height and not parse(second["text"])):
                continue
            if any(other is not line and other["left"] >= first["right"] and other["right"] <= second["left"]
                   and min(other["bottom"], piece["bottom"]) - max(other["top"], piece["top"]) > 0.5 * height for other in lines):
                continue
            letters = len(line["text"]) + len(piece["text"])
            line.update(text=f"{first['text']} {second['text']}", left=first["left"], right=max(first["right"], second["right"]),
                        top=min(line["top"], piece["top"]), bottom=max(line["bottom"], piece["bottom"]),
                        sure=(line["sure"] * len(line["text"]) + piece["sure"] * len(piece["text"])) / letters)
            break
        else:
            lines.append(dict(piece))
    return sorted(lines, key=lambda p: (p["top"], p["left"]))


def lines_from_words(words: dict[str, list], width: int, height: int) -> list[dict[str, Any]]:
    """Tesseract's word table as lines: text, box as fractions, confidence, and the values printed."""
    grouped: dict[tuple, list[int]] = {}
    for n, text in enumerate(words["text"]):
        if str(text).strip() and float(words["conf"][n]) >= 0:
            grouped.setdefault((words["block_num"][n], words["par_num"][n], words["line_num"][n]), []).append(n)
    pieces = []
    for members in grouped.values():
        sure = sum(float(words["conf"][n]) * len(str(words["text"][n])) for n in members) / sum(len(str(words["text"][n])) for n in members)
        text = sanitize_text(" ".join(str(words["text"][n]).strip() for n in members)).strip()
        if sure / 100 < LOWEST or not any(c.isalnum() for c in text):
            continue
        pieces.append({"text": text, "sure": sure / 100, "left": min(words["left"][n] for n in members),
                       "top": min(words["top"][n] for n in members),
                       "right": max(words["left"][n] + words["width"][n] for n in members),
                       "bottom": max(words["top"][n] + words["height"][n] for n in members)})
    found = []
    for line in _join(pieces):
        one: dict[str, Any] = {"text": line["text"], "confidence": round(line["sure"], 2),
                               "box": clean_box((line["left"] / width, line["top"] / height, line["right"] / width, line["bottom"] / height))}
        values = parse(line["text"])
        if values:
            one["parsed"] = values
        found.append(one)
    return found


def read_lines(picture: Any) -> list[dict[str, Any]]:
    """Every printed line of one upright picture (a PIL image)."""
    import pytesseract
    from PIL import Image

    page = picture.convert("RGB")
    if max(page.size) < ENLARGE_TO:
        page = page.resize((page.width * 2, page.height * 2), Image.LANCZOS)
    elif page.width * page.height > settings.image_ocr_max_pixels:
        scale = (settings.image_ocr_max_pixels / (page.width * page.height)) ** 0.5
        page = page.resize((max(1, int(page.width * scale)), max(1, int(page.height * scale))))
    words = pytesseract.image_to_data(page, lang=settings.tesseract_lang, config=f"--psm {PSM_SPARSE}",
                                      timeout=settings.pdf_ocr_page_timeout_seconds, output_type=pytesseract.Output.DICT)
    return lines_from_words(words, page.width, page.height)


def mark_overlays(frames: list[list[dict[str, Any]]]) -> None:
    """A line is the camera's own overlay when it stands at the same height, near the top or bottom edge, on most frames
    and at least two. A single frame says nothing about it."""
    read = [lines for lines in frames if lines]
    for lines in read:
        for line in lines:
            box = line.get("box")
            if not box or not (box[1] >= 0.85 or box[3] <= 0.15):
                continue
            middle = (box[1] + box[3]) / 2
            same = sum(any(o.get("box") and abs((o["box"][1] + o["box"][3]) / 2 - middle) < 0.015
                           and min(o["box"][2], box[2]) > max(o["box"][0], box[0]) for o in other) for other in read)
            if same >= 2 and same * 2 > len(read):
                line["overlay"] = True
