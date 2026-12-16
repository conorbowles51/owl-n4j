"""Readers of one picture or frame: printed text, objects, number plates, people, and what image search compares.

Every box is [left, top, right, bottom] as fractions of the picture that was sent. No face is looked for, compared or
named: RT-DETR finds that a person is there and where, and nothing else.
"""
from __future__ import annotations

import base64
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from loupe_vision.device import device, precision, weights

OBJECT_LEAST = float(os.getenv("VISION_OBJECT_CONFIDENCE", "0.25"))
PERSON_LEAST = float(os.getenv("VISION_PERSON_CONFIDENCE", "0.5"))
TRACK_LEAST = 0.1    # ByteTrack also uses the detections a reader would drop, to carry a person through a blur
TEXT_LEAST = 0.5
PLATE = "license plate"
PLATE_SURE = 0.85    # a plate read less surely than this is marked unclear
MOST_LABELS = 60


def standing_labels() -> list[str]:
    path = Path(os.getenv("VISION_LABELS", Path(__file__).resolve().parent.parent / "labels.txt"))
    return [line.strip() for line in path.read_text().splitlines() if line.strip() and not line.startswith("#")]


def clean_box(left: float, top: float, right: float, bottom: float) -> list[float] | None:
    box = [round(min(1.0, max(0.0, float(v))), 4) for v in (left, top, right, bottom)]
    return box if box[2] > box[0] and box[3] > box[1] else None


def overlap(box: np.ndarray, others: np.ndarray) -> np.ndarray:
    across = np.minimum(box[2], others[:, 2]) - np.maximum(box[0], others[:, 0])
    down = np.minimum(box[3], others[:, 3]) - np.maximum(box[1], others[:, 1])
    both = np.clip(across, 0, None) * np.clip(down, 0, None)
    area = (others[:, 2] - others[:, 0]) * (others[:, 3] - others[:, 1]) + (box[2] - box[0]) * (box[3] - box[1])
    return both / np.maximum(area - both, 1e-9)


def best_of_overlapping(boxes: np.ndarray, sure: np.ndarray, most: float = 0.5) -> list[int]:
    """The surest box of each heap of boxes on the same thing."""
    left, kept = list(np.argsort(-sure)), []
    while left:
        first = left.pop(0)
        kept.append(int(first))
        if left:
            near = overlap(boxes[first], boxes[left])
            left = [n for n, o in zip(left, near) if o < most]
    return kept


# --- printed text: PaddleOCR's PP-OCR models ------------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _ocr():
    from rapidocr import RapidOCR

    folder = weights("ppocr")
    return RapidOCR(params={
        "Global.log_level": "error", "Global.text_score": TEXT_LEAST, "Global.max_side_len": 4000,
        "EngineConfig.onnxruntime.intra_op_num_threads": int(os.getenv("VISION_THREADS", "4")),
        "Det.model_path": str(folder / "det.onnx"), "Cls.model_path": str(folder / "cls.onnx"),
        "Rec.model_path": str(folder / "rec.onnx")})


def text(picture: Image.Image) -> list[dict[str, Any]]:
    """Each printed line: text, confidence, box; how far it climbs or falls (slope, in pixels) and how tall its print is,
    as a fraction of the picture, so that a tilted receipt's amounts are put beside their own labels."""
    shown = np.asarray(picture)[:, :, ::-1]  # the models were trained on blue, green, red
    found = _ocr()(shown)
    if found is None or found.boxes is None:
        return []
    lines = []
    for corners, words, sure in zip(found.boxes, found.txts, found.scores):
        across, down = corners[:, 0] / picture.width, corners[:, 1] / picture.height
        box = clean_box(across.min(), down.min(), across.max(), down.max())
        if str(words).strip():
            along, side = corners[1] - corners[0], corners[3] - corners[0]
            lines.append({"text": str(words).strip(), "confidence": round(float(sure), 3), **({"box": box} if box else {}),
                          "slope": round(float(along[1] / along[0]), 4) if along[0] > 0 else None,
                          "tall": round(float(np.hypot(*side)) / picture.height, 5)})
    return lines


# --- objects by name: OWLv2 ------------------------------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _owl():
    from transformers import Owlv2ForObjectDetection, Owlv2Processor

    folder = str(weights("owlv2"))
    model = Owlv2ForObjectDetection.from_pretrained(folder, local_files_only=True, dtype=precision()).to(device()).eval()
    return Owlv2Processor.from_pretrained(folder, local_files_only=True), model


def objects(picture: Image.Image, labels: list[str], least: float = OBJECT_LEAST) -> list[dict[str, Any]]:
    """Where each named thing is seen. ``labels`` are plain nouns; two names for one thing give the surer one."""
    import torch

    if not labels:
        return []
    labels = labels[:MOST_LABELS]
    processor, model = _owl()
    asked = processor(text=[[f"a photo of a {label}" for label in labels]], images=picture, return_tensors="pt").to(device())
    asked["pixel_values"] = asked["pixel_values"].to(precision())
    with torch.inference_mode():
        out = model(**asked)
    sure, which = torch.sigmoid(out.logits[0].float()).max(dim=-1)
    sure, which, centre = sure.cpu().numpy(), which.cpu().numpy(), out.pred_boxes[0].float().cpu().numpy()
    held = sure >= least
    sure, which, centre = sure[held], which[held], centre[held]
    # OWLv2 sees the picture at the top left of a grey square as wide as its longest side
    side = max(picture.size)
    boxes = np.stack([centre[:, 0] - centre[:, 2] / 2, centre[:, 1] - centre[:, 3] / 2,
                      centre[:, 0] + centre[:, 2] / 2, centre[:, 1] + centre[:, 3] / 2], axis=1) if len(centre) else np.zeros((0, 4))
    boxes = boxes * side / np.array([picture.width, picture.height, picture.width, picture.height])
    found = []
    for n in best_of_overlapping(boxes, sure, 0.6):
        box = clean_box(*boxes[n])
        if box:
            found.append({"label": labels[int(which[n])], "confidence": round(float(sure[n]), 3), "box": box})
    return found


def plates(picture: Image.Image, found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The characters on each number plate OWLv2 found, read by the text models from an enlarged cut-out."""
    read = []
    for thing in found:
        if thing["label"] != PLATE:
            continue
        left, top, right, bottom = thing["box"]
        edge_x, edge_y = (right - left) * 0.08, (bottom - top) * 0.12
        cut = picture.crop((int(max(0, left - edge_x) * picture.width), int(max(0, top - edge_y) * picture.height),
                            int(min(1, right + edge_x) * picture.width) + 1, int(min(1, bottom + edge_y) * picture.height) + 1))
        larger = max(1.0, min(8.0, 400 / cut.width))
        cut = cut.resize((round(cut.width * larger), round(cut.height * larger)), Image.LANCZOS)
        framed = Image.new("RGB", (cut.width + 80, cut.height + 80), (127, 127, 127))  # the text finder needs a margin
        framed.paste(cut, (40, 40))
        lines = [line for line in text(framed) if line.get("box") and len(re.sub(r"[^A-Za-z0-9]", "", line["text"])) >= 3]
        if not lines:
            continue
        tallest = max(lines, key=lambda line: line["box"][3] - line["box"][1])  # the state's name is printed smaller
        value = re.sub(r"[^A-Z0-9]", "", tallest["text"].upper())
        one = {"text": tallest["text"], "value": value, "confidence": tallest["confidence"], "box": thing["box"]}
        if tallest["confidence"] < PLATE_SURE:
            one["unclear"] = "The characters are read with low confidence."
        read.append(one)
    return read


# --- people: RT-DETR's person class ------------------------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _detr():
    from transformers import RTDetrForObjectDetection, RTDetrImageProcessor

    folder = str(weights("rtdetr"))
    model = RTDetrForObjectDetection.from_pretrained(folder, local_files_only=True, dtype=precision()).to(device()).eval()
    person = next(n for n, name in model.config.id2label.items() if name == "person")
    return RTDetrImageProcessor.from_pretrained(folder, local_files_only=True), model, int(person)


def people(pictures: list[Image.Image], least: float = PERSON_LEAST) -> list[list[dict[str, Any]]]:
    """For each picture, where a person is seen."""
    import torch

    processor, model, person = _detr()
    shown = processor(images=pictures, return_tensors="pt")["pixel_values"].to(device(), precision())
    with torch.inference_mode():
        out = model(pixel_values=shown)
    sure_all, boxes_all = torch.sigmoid(out.logits.float())[:, :, person].cpu().numpy(), out.pred_boxes.float().cpu().numpy()
    answer = []
    for sure, centre in zip(sure_all, boxes_all):
        held = sure >= least
        sure, centre = sure[held], centre[held]
        boxes = np.stack([centre[:, 0] - centre[:, 2] / 2, centre[:, 1] - centre[:, 3] / 2,
                          centre[:, 0] + centre[:, 2] / 2, centre[:, 1] + centre[:, 3] / 2], axis=1)
        found = [(clean_box(*boxes[n]), float(sure[n])) for n in best_of_overlapping(boxes, sure, 0.8)]
        answer.append([{"box": box, "confidence": round(s, 3)} for box, s in found if box])
    return answer


# --- image search: SigLIP, and the perceptual hash ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _siglip():
    from transformers import AutoProcessor, SiglipModel

    folder = str(weights("siglip"))
    model = SiglipModel.from_pretrained(folder, local_files_only=True, dtype=precision()).to(device()).eval()
    return AutoProcessor.from_pretrained(folder, local_files_only=True), model


def _packed(numbers: Any) -> str:
    one = numbers[0].float().cpu().numpy()
    return base64.b64encode((one / np.linalg.norm(one)).astype("<f2").tobytes()).decode("ascii")


def picture_vector(picture: Image.Image) -> str:
    import torch

    processor, model = _siglip()
    shown = processor(images=picture, return_tensors="pt")["pixel_values"].to(device(), precision())
    with torch.inference_mode():
        return _packed(model.get_image_features(pixel_values=shown))


def words_vector(words: str) -> str:
    import torch

    processor, model = _siglip()
    asked = processor(text=[words.lower()], padding="max_length", truncation=True, return_tensors="pt").to(device())
    with torch.inference_mode():
        return _packed(model.get_text_features(**asked))


def perceptual_hash(picture: Image.Image) -> str:
    """64 bits of what the picture looks like. Copies saved again, resized or lightly edited differ in few of them."""
    from scipy.fft import dctn

    small = np.asarray(picture.convert("L").resize((32, 32), Image.LANCZOS), dtype=np.float64)
    low = dctn(small, norm="ortho")[:8, :8].ravel()
    bits = low > np.median(low[1:])
    return f"{int(''.join('1' if b else '0' for b in bits), 2):016x}"
