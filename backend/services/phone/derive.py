"""Machine-generated text from phone media (03 section 8.3, M-3).

On request, a photo's text is read (OCR, by the Tesseract program on this server) or an audio file is transcribed
(Whisper, from a model file already on this server). The result is stored in ``phone_derived_texts`` with the model
and its version, it is searchable as its own group ("Machine-generated text"), and it is always shown with the
label ``label()`` beside the original. The original file is never changed.

Nothing here makes a network request. The work runs in a child process with a memory cap and a time limit; the
child refuses every outbound connection before it loads anything, and a transcription model that is not already on
disk is refused with words, never downloaded.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path

from sqlalchemy import text

from services.phone import fold as F

log = logging.getLogger(__name__)

KINDS = {"ocr": "Read text in this image", "transcript": "Transcribe this audio"}
OCR_CATEGORIES = {"Image"}
UNCATEGORISED = {"", "Uncategorized"}
TRANSCRIPT_CATEGORIES = {"Audio", "Video"}
MAX_ATTEMPTS = 2
TIMEOUT_SECONDS = {"ocr": 300, "transcript": 3 * 3600}
# a running reading whose worker stopped (restart, crash) is taken up again once its kind's time limit has passed
# with a margin: an image after 15 minutes, not after the three hours a transcript may take
STALE_MARGIN_SECONDS = 600
STALE_SECONDS = {k: v + STALE_MARGIN_SECONDS for k, v in TIMEOUT_SECONDS.items()}
IDLE_SECONDS = 5
NO_MODEL = ("The transcription model is not installed on this server, so this audio cannot be transcribed here. "
            "Nothing was sent anywhere.")
EMPTY = ("This file is an empty placeholder in the production (it holds no bytes), so there is nothing to read. "
         "Nothing was sent anywhere.")
NO_OCR = "The text reader (Tesseract) is not installed on this server. Nothing was sent anywhere."
STOPPED = "Reading this file stopped twice; it may be too large or damaged. The original is unchanged."


class DeriveError(ValueError):
    pass


_PHONE_MEDIA = Path(__file__).resolve().parents[3] / "evidence-engine" / "app" / "pipeline" / "phone_media.py"


def phone_media():
    """The phone media entry point (05-S12, ``evidence-engine/app/pipeline/phone_media.py``): sniffing, the provider
    policy and model identity. Loaded by path because the backend and the engine are separate packages; it is
    standard library only."""
    mod = _PHONE_MEDIA_LOADED.get("mod")
    if mod is not None:
        return mod
    # one load at a time, and handed out only once it is whole: two requests at once (a conversation window and a
    # translation list, 30 Nov) otherwise saw the module still loading, without PROVIDER_WORDS, and failed
    with _PHONE_MEDIA_LOCK:
        mod = _PHONE_MEDIA_LOADED.get("mod")
        if mod is None:
            import importlib.util
            path = _PHONE_MEDIA if _PHONE_MEDIA.exists() else _PHONE_MEDIA.with_suffix(".pyc")  # no source shipped
            spec = importlib.util.spec_from_file_location("loupe_phone_media", path)
            mod = importlib.util.module_from_spec(spec)
            sys.modules["loupe_phone_media"] = mod  # dataclasses look the module up while it loads
            try:
                spec.loader.exec_module(mod)
            except BaseException:
                sys.modules.pop("loupe_phone_media", None)
                raise
            _PHONE_MEDIA_LOADED["mod"] = mod
    return mod


_PHONE_MEDIA_LOCK = threading.Lock()
_PHONE_MEDIA_LOADED: dict = {}


def tesseract_languages() -> str:
    return os.environ.get("LOUPE_TESSERACT_LANG") or "eng"


def whisper_model_path() -> Path:
    return Path(os.environ.get("LOUPE_WHISPER_MODEL_PATH") or Path.home() / ".cache" / "whisper" / "base.pt")


def provider_words(provider):
    """The setting the output was made under, shown on every output (05 17.4 point 3). Rows made before the
    provider was recorded say so rather than claim one."""
    if provider is None:
        return "Where this was made was not recorded."
    return phone_media().PROVIDER_WORDS.get(provider, "Made by %s." % provider)


def _day(at):
    from services.phone import time_display as T
    return T.format_day_header(T.day_of(at, "UTC")) if at is not None else "an unknown date"


# the mark every machine text carries until a person confirms or corrects it (COMMON rule 5)
NOT_CONFIRMED = "Read by Loupe · not confirmed"


def origin(d) -> dict:
    """The one origin mark of 07 4.6 for a machine text: corrected, confirmed, or machine-generated and not yet
    confirmed. ``confirmed`` is True only when a person stands behind the text that is used."""
    if d.get("state") != "done":
        return {"state": "pending", "words": None, "confirmed": False}
    corrected, confirmed = d.get("corrected_at"), d.get("confirmed_at")
    if corrected is not None and (confirmed is None or confirmed < corrected):
        return {"state": "corrected", "confirmed": True,
                "words": "Corrected by %s on %s: %s" % (d.get("corrected_by_name") or "a person", _day(corrected),
                                                         d.get("correction_reason") or "")}
    if confirmed is not None:
        return {"state": "confirmed", "confirmed": True,
                "words": "Confirmed by %s on %s" % (d.get("confirmed_by_name") or "a person", _day(confirmed))}
    return {"state": "machine", "confirmed": False,
            "words": ("%s. Machine-generated by %s %s on %s." % (
                NOT_CONFIRMED, d.get("model") or "a model", d.get("model_version") or "",
                _day(d.get("finished_at")))).replace("  ", " ")}


def label(model, version, finished_at) -> str:
    from services.phone import time_display as T
    when = T.format_day_header(T.day_of(finished_at, "UTC")) if finished_at is not None else "an unknown date"
    return "Machine-generated by %s %s on %s. The original is above." % (model or "a model", version or "", when)


def _out(r) -> dict:
    d = dict(r._mapping)
    out = {"id": str(d["id"]), "file_uid": str(d["file_uid"]), "kind": d["kind"], "state": d["state"],
           "text": d["text"], "model": d["model"], "model_version": d["model_version"],
           "segments": d["segments"] or [], "error": d["error"],
           "created_at": d["created_at"].isoformat() if d["created_at"] else None,
           "finished_at": d["finished_at"].isoformat() if d["finished_at"] else None,
           "machine_generated": True,
           "model_id": d.get("model_id"), "weights_sha256": d.get("weights_sha256"),
           "input_sha256": d.get("input_sha256"), "parameters": d.get("parameters"),
           "provider": d.get("provider"), "language": d.get("language"),
           "duration_seconds": d.get("duration_seconds"), "sniffed_container": d.get("sniffed_container")}
    out["provider_words"] = provider_words(d.get("provider"))
    # a person's correction or confirmation (07 4.6): the machine text stays in "text" and stays shown
    out.update({"corrected_text": d.get("corrected_text"), "correction_reason": d.get("correction_reason"),
                "corrected_by": d.get("corrected_by_name"),
                "corrected_at": d["corrected_at"].isoformat() if d.get("corrected_at") else None,
                "confirmed_by": d.get("confirmed_by_name"),
                "confirmed_at": d["confirmed_at"].isoformat() if d.get("confirmed_at") else None})
    out["effective_text"] = d.get("corrected_text") if d.get("corrected_text") is not None else d["text"]
    out["origin"] = origin(d)
    out["label"] = label(d["model"], d["model_version"], d["finished_at"]) if d["state"] == "done" else None
    return out


def request(conn, case_id, file_uid, kind, user_id=None) -> dict:
    """Queue a reading of one file. A reading already queued or running for the same file and kind is returned
    instead of a second one."""
    if kind not in KINDS:
        raise DeriveError("Choose a photo to read or an audio file to transcribe.")
    from services.phone.media import file_uid_text
    file_uid = file_uid_text(file_uid)
    f = conn.execute(text("SELECT extraction_id, category, verification FROM pv_file WHERE case_id = :c AND "
                          "file_uid = CAST(:u AS uuid)"), {"c": str(case_id), "u": file_uid}).first() if file_uid else None
    if f is None:
        raise LookupError("This file is not in this case.")
    allowed = OCR_CATEGORIES if kind == "ocr" else TRANSCRIPT_CATEGORIES
    # The report's category decides, except for a file it left uncategorised: then the file's bytes decide when it
    # is read (05 17.4 point 1).
    if (f.category or "") not in allowed and (f.category or "") not in UNCATEGORISED:
        raise DeriveError("Text can be read only from photos, and transcripts made only from audio or video."
                          if kind == "ocr" else "Only audio or video can be transcribed.")
    if f.verification == "missing":
        from services.phone.media import MISSING_WORDS
        raise DeriveError(MISSING_WORDS)
    if f.verification == "empty_placeholder":
        raise DeriveError(EMPTY)
    # one open reading per file and kind (unique partial index): a second request at the same moment inserts
    # nothing and gets the reading already open
    r = conn.execute(text(
        "INSERT INTO phone_derived_texts (id, case_id, extraction_id, file_uid, kind, created_by_user_id) VALUES "
        "(:i, :c, :e, :u, :k, :by) ON CONFLICT (case_id, file_uid, kind) WHERE state IN ('queued', 'running') "
        "DO NOTHING RETURNING *"),
        {"i": uuid.uuid4(), "c": str(case_id), "e": f.extraction_id, "u": str(file_uid), "k": kind,
         "by": str(user_id) if user_id else None}).first()
    if r is None:
        # the reading already open may be waiting in a batch: a person asking for it moves it ahead of the batch,
        # and a cancel of the batch keeps it (M-5)
        r = conn.execute(text("UPDATE phone_derived_texts SET asked_by_person = true WHERE case_id = :c AND "
                              "file_uid = :u AND kind = :k AND state IN ('queued', 'running') RETURNING *"),
                         {"c": str(case_id), "u": str(file_uid), "k": kind}).first()
    return _out(r)


# The one text of each file and kind that search, the PDF and assessments use: the latest a person corrected or
# confirmed, else the latest finished. A later machine reading never displaces a person's reading (07 4.6).
IN_USE_ORDER = ("ORDER BY d.file_uid, d.kind, greatest(d.corrected_at, d.confirmed_at) DESC NULLS LAST, "
                "d.finished_at DESC, d.id")


def list_for(conn, case_id, file_uid) -> list:
    from services.phone.media import file_uid_text
    file_uid = file_uid_text(file_uid)
    if file_uid is None:
        return []
    rows = [_out(r) for r in conn.execute(text(
        "SELECT * FROM phone_derived_texts WHERE case_id = :c AND file_uid = CAST(:u AS uuid) ORDER BY created_at DESC"),
        {"c": str(case_id), "u": str(file_uid)})]
    used = {str(i) for (i,) in conn.execute(text(
        "SELECT DISTINCT ON (d.file_uid, d.kind) d.id FROM phone_derived_texts d WHERE d.case_id = :c AND "
        "d.file_uid = CAST(:u AS uuid) AND d.state = 'done' " + IN_USE_ORDER), {"c": str(case_id), "u": str(file_uid)})}
    for r in rows:
        r["in_use"] = r["id"] in used
    return rows


# ---- the work ------------------------------------------------------------------------------------------------------

# run first in every child: no connection can leave the process, whatever a library tries
GUARD = r'''
import socket
def _refuse(*a, **k):
    raise OSError("outbound connections are refused while reading evidence")
socket.socket.connect = _refuse
socket.socket.connect_ex = _refuse
socket.create_connection = _refuse
'''
_CHILD = GUARD + r'''
import json, os, resource, sys
mb = int(os.environ.get("LOUPE_PHONE_DERIVE_MEMORY_MB", "6144"))
resource.setrlimit(resource.RLIMIT_AS, (mb * 1024 * 1024, mb * 1024 * 1024))
kind, model = sys.argv[1], sys.argv[2]
if kind == "transcript":
    # one model load for every file of the draw (a child started per file spent 4 s of a 7.7 s voice note loading)
    paths = json.load(sys.stdin)
    import whisper
    m = whisper.load_model(model, device="cpu", download_root=os.path.dirname(model))
    v = getattr(whisper, "__version__", "")
    for i, path in enumerate(paths):
        try:
            r = m.transcribe(path, fp16=False, verbose=None)
        except Exception as e:  # noqa: BLE001 - stated against this file; the others are still read
            print(json.dumps({"i": i, "error": type(e).__name__}), flush=True)
            continue
        seg = [{"start": round(float(s["start"]), 2), "end": round(float(s["end"]), 2), "text": s["text"].strip()}
               for s in r.get("segments", [])]
        print(json.dumps({"i": i, "text": (r.get("text") or "").strip(), "segments": seg,
                          "language": r.get("language"), "package_version": v}), flush=True)
'''


def _tesseract_version():
    try:
        out = subprocess.run(["tesseract", "--version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    first = (out.stdout or out.stderr or "").strip().splitlines()
    return first[0].split()[-1] if first else None


# A small photo is also read enlarged, and the reading with more confident words is kept (lx-demo m111023194731418,
# 10 Nov 2026): serial labels about 20 px high in 480x360 photos read 1 of 8 exactly at their own size and 8 of 8
# with the shorter side enlarged to 1,000 px. Enlarging alone is not better everywhere: on 180 sampled images of
# the three phone reference cases (20 with text) it gave fewer confident words on 7 (278 -> 260 on one), so the
# own-size reading stays unless the enlarged one has more words read with confidence 60 or more.
ENLARGE_SHORT_SIDE = 1000
ENLARGE_MAX_FACTOR = 3.0
ENLARGE_MAX_PIXELS = 40_000_000
CONFIDENT = 60


def _enlarged(path):
    """(the enlarged copy or None, what was done). The original is never changed; an image Pillow cannot open, or
    one already large, is not enlarged and says why."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            w, h = im.size
            short = min(w, h)
            if not short or short >= ENLARGE_SHORT_SIDE:
                return None, {"enlarged": "no: the shorter side is %d px" % short}
            f = min(ENLARGE_MAX_FACTOR, ENLARGE_SHORT_SIDE / short)
            size = (round(w * f), round(h * f))
            if size[0] * size[1] > ENLARGE_MAX_PIXELS:
                return None, {"enlarged": "no: %dx%d px is too large to enlarge" % (w, h)}
            im = im.convert("RGB") if im.mode not in ("RGB", "L") else im
            out = path.with_name(path.stem + "-enlarged.png")
            im.resize(size, Image.LANCZOS).save(out, "PNG")
    except Exception:  # noqa: BLE001 - the reader opens formats Pillow does not (JPEG 2000, PNM): read as it is
        return None, {"enlarged": "no: this image could not be opened to enlarge it"}
    return out, {"enlarged": {"factor": round(f, 2), "from_px": [w, h], "to_px": list(size), "filter": "Lanczos"}}


def _tesseract(path, tessdata, langs, cap):
    """(text, words read with confidence CONFIDENT or more) from one run writing the text and the word table."""
    base = path.with_name(path.name + "-read")
    r = subprocess.run(["tesseract", str(path), str(base), "--tessdata-dir", str(tessdata), "-l", langs,
                        "-c", "tessedit_create_txt=1", "-c", "tessedit_create_tsv=1"],
                       capture_output=True, text=True,
                       timeout=TIMEOUT_SECONDS["ocr"], preexec_fn=cap, env={"PATH": os.environ.get("PATH", ""),
                                                                            "OMP_THREAD_LIMIT": "1"})
    if r.returncode != 0:
        raise DeriveError("The text reader could not read this image. The original is unchanged.")
    words = 0
    for line in Path(str(base) + ".tsv").read_text(errors="replace").splitlines()[1:]:
        cells = line.split("\t")
        try:
            words += len(cells) == 12 and bool(cells[11].strip()) and float(cells[10]) >= CONFIDENT
        except ValueError:
            continue
    return Path(str(base) + ".txt").read_text(errors="replace").strip(), words


def _ocr(path):
    version = _tesseract_version()
    pm = phone_media()
    langs = tesseract_languages()
    if version is None:
        raise DeriveError(NO_OCR)
    tessdata = pm.tessdata_dir(langs)
    if tessdata is None:
        raise DeriveError("The text reader has no language data for %s on this server. Nothing was sent anywhere."
                          % langs)
    ident = pm.tesseract_identity(version, tessdata, langs)
    import resource

    def cap():
        mb = int(os.environ.get("LOUPE_PHONE_DERIVE_MEMORY_MB", "6144"))
        resource.setrlimit(resource.RLIMIT_AS, (mb * 1024 * 1024, mb * 1024 * 1024))
    path = Path(path)
    text, confident = _tesseract(path, tessdata, langs, cap)
    big, enlarged = _enlarged(path)
    if big is not None:
        big_text, big_confident = _tesseract(big, tessdata, langs, cap)
        use = big_confident > confident
        enlarged["enlarged"].update(confident_words={"own_size": confident, "enlarged": big_confident},
                                    used="enlarged" if use else "own size")
        if use:
            text = big_text
    return dict(ident, text=text, segments=[], version=ident["model_version"],
                parameters={"languages": langs, "page_segmentation": "automatic (tesseract default 3)",
                            "engine": "tesseract default", "threads": 1, **enlarged})


NO_SOUND = "This file has no sound track, so there is nothing to transcribe. The original is unchanged."
COULD_NOT = "This audio could not be transcribed. The original is unchanged."


class NoSoundTrack(DeriveError):
    pass


def _streams(path):
    """The kinds of stream in a file by ffprobe ("audio", "video"), or None when ffprobe cannot tell."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "json", str(path)],
                           capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            return None
        return [s.get("codec_type") for s in (json.loads(r.stdout or "{}").get("streams") or [])]
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def _transcribe_many(paths, timeout=None):
    """One child for every file: a result dict or a DeriveError per path, in order. A file ffprobe reads as having
    streams but no sound is refused before the model runs (measured 30 Nov: 71 of 150 sampled videos of one case)."""
    from services import local_models
    local = local_models.enabled()
    model = whisper_model_path()
    if not local and not model.is_file():
        raise DeriveError(NO_MODEL)
    out = [None] * len(paths)
    todo = []
    for i, p in enumerate(paths):
        st = _streams(p)
        if st and "audio" not in st:
            out[i] = NoSoundTrack(NO_SOUND)
        else:
            todo.append(i)
    if local:
        for i in todo:
            try:
                out[i] = _transcribe_by_server(paths[i], timeout)
            except local_models.LocalModelUnavailable as e:
                raise DeriveError(str(e)) from e
            except Exception:  # noqa: BLE001 - stated against this file; the others are still read
                log.exception("whisper.cpp could not transcribe a phone file")
                out[i] = DeriveError(COULD_NOT)
        return out
    if not todo:
        return out
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LOUPE_PHONE_DERIVE_MEMORY_MB")}
    env.update({"HF_HUB_OFFLINE": "1", "OMP_NUM_THREADS": "2"})
    r = subprocess.run([sys.executable, "-I", "-c", _CHILD, "transcript", str(model)],
                       input=json.dumps([str(paths[i]) for i in todo]), capture_output=True, text=True,
                       timeout=timeout or TIMEOUT_SECONDS["transcript"], env=env)
    if "No module named 'whisper'" in (r.stderr or ""):
        raise DeriveError(NO_MODEL)
    got = {}
    for line in (r.stdout or "").splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict) and "i" in d:
            got[int(d["i"])] = d
    for k, i in enumerate(todo):
        d = got.get(k)
        if d is None or "error" in d:
            out[i] = DeriveError(COULD_NOT)
            continue
        ident = phone_media().whisper_identity(model, d.get("package_version"))
        d = {x: y for x, y in d.items() if x != "i"}
        out[i] = dict(d, **ident, version=ident["model_version"],
                      parameters={"device": "cpu", "fp16": False, "task": "transcribe",
                                  "language": "detected by the model", "threads": int(env["OMP_NUM_THREADS"]),
                                  "files_in_this_run": len(todo)})
    return out


def _transcribe_by_server(path, timeout=None):
    """One file by this installation's own whisper.cpp server (services/local_models.py)."""
    from services import local_models
    speech = local_models.config()["speech"]
    heard = local_models.transcribe(path, timeout=timeout or TIMEOUT_SECONDS["transcript"])
    return {"text": heard["text"], "language": heard["language"],
            "segments": [{k: s[k] for k in ("start", "end", "text")} for s in heard["segments"]],
            "model": "Whisper", "model_id": local_models.speech_label(), "model_version": speech.get("model"),
            "version": speech.get("model"), "weights_sha256": speech.get("sha256"), "provider": phone_media().LOCAL,
            "parameters": {"program": "whisper.cpp", "task": "transcribe", "temperature": 0,
                           "language": "detected by the model" if speech.get("language", "auto") == "auto"
                           else speech["language"]}}


def _transcribe(path):
    got = _transcribe_many([path])[0]
    if isinstance(got, Exception):
        raise got
    return got


def _duration(path):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                           capture_output=True, text=True, timeout=60)
        d = (json.loads(r.stdout or "{}").get("format") or {}).get("duration")
        return float(d) if d not in (None, "N/A") else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def fetch(conn, case_id, file_uid, kind, folder) -> tuple:
    """Copy the file's bytes into ``folder`` (hashing them on the way) and decide what the file is from its first
    bytes. Returns (path, facts recorded with the reading)."""
    import hashlib

    from services.phone import media
    pm = phone_media()
    pm.provider_for(kind)  # local only; a third-party provider would need a recorded case setting (05 17.4 point 3)
    name, _size, opener = media.content(conn, case_id, file_uid)
    raw = Path(folder) / "file"
    h = hashlib.sha256()
    with opener() as src, open(raw, "wb") as dst:
        while True:
            chunk = src.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            dst.write(chunk)
    found = pm.kind_of(raw, name)
    _check_kind(kind, found)
    wanted = ("image",) if kind == "ocr" else ("audio", "video")
    use_suffix = found.suffix and (found.container != "by-name" or found.kind in wanted)
    path = raw.rename(raw.with_suffix(found.suffix)) if use_suffix else raw
    # what the bytes said; a guess from the name is not recorded as the file's kind
    return path, {"input_sha256": h.hexdigest(),
                  "sniffed_container": "unrecognised" if found.container == "by-name" else found.container}


def read_file(conn, case_id, file_uid, kind) -> dict:
    """Copy the file to a private temporary folder, read it in a child process, delete the copy."""
    with tempfile.TemporaryDirectory(prefix="loupe-derive-") as d:
        path, facts = fetch(conn, case_id, file_uid, kind, d)
        got = _ocr(path) if kind == "ocr" else _transcribe(path)
        got.update(facts)
        if kind == "transcript":
            got["duration_seconds"] = _duration(path)
        return got


NOT_IMAGE = ("This file's contents are not a picture the text reader can open (its first bytes name %s). "
             "Nothing was read; the original is unchanged.")
NOT_AUDIO = ("This file's contents are not audio or video (its first bytes name %s). Nothing was transcribed; the "
             "original is unchanged.")
HEIF = ("This photo is stored as HEIC, which the text reader on this server cannot open. Nothing was read; the "
        "original is unchanged.")


def _check_kind(kind, found):
    """Refuse only when the bytes positively name another kind. Bytes that name nothing go to the reader, which
    decides (Tesseract opens JPEG 2000 and PNM; ffmpeg opens WMA, FLV, MTS and more than this sniffer names)."""
    if not found.recognised or found.container == "by-name":
        return  # only the bytes can refuse; a name is a guess
    what = "a %s file" % found.container.upper()
    if kind == "ocr":
        if found.kind != "image":
            raise DeriveError(NOT_IMAGE % what)
        if found.container == "heif":
            raise DeriveError(HEIF)
    elif found.kind not in ("audio", "video"):
        raise DeriveError(NOT_AUDIO % what)


def _claim(engine):
    while True:
        with engine.begin() as c:
            r = c.execute(text(
                "SELECT id, state, attempts FROM phone_derived_texts WHERE state = 'queued' OR (state = 'running' AND "
                "started_at < now() - make_interval(secs => CASE kind WHEN 'ocr' THEN :so ELSE :st END)) "
                # a reading a person asked for is drawn before batch readings (M-5)
                "ORDER BY (batch_id IS NOT NULL AND NOT asked_by_person), created_at FOR UPDATE SKIP LOCKED LIMIT 1"),
                {"so": STALE_SECONDS["ocr"], "st": STALE_SECONDS["transcript"]}).one_or_none()
            if r is None:
                return None
            if r.state == "running" and r.attempts >= MAX_ATTEMPTS:
                c.execute(text("UPDATE phone_derived_texts SET state = 'failed', error = :e, finished_at = now() "
                               "WHERE id = :i"), {"e": STOPPED, "i": r.id})
                continue
            return c.execute(text(
                "UPDATE phone_derived_texts SET state = 'running', started_at = clock_timestamp(), error = NULL, "
                "attempts = attempts + 1 WHERE id = :i RETURNING id, case_id, file_uid, kind, started_at"),
                {"i": r.id}).first()


# Automatic transcripts of voice-note-sized files share one child (one model load): measured 30 Nov on this host,
# Whisper base took 7.7 s for a 5 s voice note in a child of its own and 3.5 s once loaded.
BATCH_FILES = 8
BATCH_MAX_BYTES = 20 * 1024 * 1024
_SHARES = ("d.kind = 'transcript' AND NOT d.asked_by_person AND NOT d.solo AND EXISTS (SELECT 1 FROM "
           "phone_derive_batches b WHERE b.id = d.batch_id AND b.scope ->> 'automatic' = 'true') AND EXISTS (SELECT 1 "
           "FROM pv_file f WHERE f.case_id = d.case_id AND f.file_uid = d.file_uid AND coalesce(f.disk_size, f.size, 0) "
           "<= :mb)")


def _claim_more(engine, first, n):
    """Up to ``n`` more waiting automatic transcripts to read in the same child as ``first``, when it may share."""
    if n <= 0 or first.kind != "transcript":
        return []
    with engine.begin() as c:
        if not c.execute(text("SELECT 1 FROM phone_derived_texts d WHERE d.id = :i AND " + _SHARES),
                         {"i": first.id, "mb": BATCH_MAX_BYTES}).first():
            return []
        ids = [r.id for r in c.execute(text(
            "SELECT d.id FROM phone_derived_texts d WHERE d.state = 'queued' AND " + _SHARES +
            " ORDER BY d.created_at FOR UPDATE OF d SKIP LOCKED LIMIT :n"), {"mb": BATCH_MAX_BYTES, "n": n})]
        if not ids:
            return []
        return c.execute(text(
            "UPDATE phone_derived_texts SET state = 'running', started_at = clock_timestamp(), error = NULL, "
            "attempts = attempts + 1 WHERE id = ANY(:i) RETURNING id, case_id, file_uid, kind, started_at"),
            {"i": ids}).fetchall()


def _store(engine, job, got):
    body = got.get("text") or ""
    with engine.begin() as c:
        c.execute(text(
            "UPDATE phone_derived_texts SET state = 'done', text = :x, text_folded = :f, model = :m, "
            "model_version = :v, segments = CAST(:s AS jsonb), model_id = :mi, weights_sha256 = :w, "
            "input_sha256 = :ih, provider = :pr, sniffed_container = :sc, language = :lg, "
            "duration_seconds = :du, parameters = CAST(:pa AS jsonb), finished_at = now() WHERE id = :i AND "
            "state = 'running' AND started_at = :t"),
            dict(i=job.id, t=job.started_at, x=body, f=F.fold(body), m=got["model"], v=got["version"],
                 s=json.dumps(got.get("segments") or []), mi=got.get("model_id"),
                 w=got.get("weights_sha256"), ih=got.get("input_sha256"), pr=got.get("provider"),
                 sc=got.get("sniffed_container"), lg=got.get("language"), du=got.get("duration_seconds"),
                 pa=json.dumps(got.get("parameters") or {})))
    return {"id": str(job.id), "state": "done"}


def _fail(engine, job, e):
    from services.phone.archive_member import MemberDamaged
    if isinstance(e, (DeriveError, LookupError, MemberDamaged)):
        words = str(e)
    elif isinstance(e, subprocess.TimeoutExpired):
        words = "Reading this file took too long and was stopped. The original is unchanged."
    else:
        ref = uuid.uuid4().hex[:8]
        log.error("phone derived text %s failed (reference %s)", job.id, ref, exc_info=e)
        words = "This file could not be read. The original is unchanged. Reference: %s." % ref
    # a file with no sound track is not a failure of the reader: it is counted apart on the progress line
    params = json.dumps({"no_sound_track": True}) if isinstance(e, NoSoundTrack) else None
    with engine.begin() as c:
        c.execute(text("UPDATE phone_derived_texts SET state = 'failed', error = :e, finished_at = now(), "
                       "parameters = coalesce(CAST(:p AS jsonb), parameters) WHERE id = :i AND state = 'running' AND "
                       "started_at = :t"), {"i": job.id, "t": job.started_at, "e": words, "p": params})
    return {"id": str(job.id), "state": "failed"}


def _run_one(engine, job):
    try:
        with engine.connect() as c:
            got = read_file(c, job.case_id, job.file_uid, job.kind)
    except Exception as e:  # noqa: BLE001
        return _fail(engine, job, e)
    return _store(engine, job, got)


def _run_many(engine, jobs):
    """Read several automatic transcripts in one child. A draw that stops as a whole (too long, killed) is drawn
    again one file at a time, so a failure is stated against the file that failed."""
    import contextlib
    out, ready = [], []
    with contextlib.ExitStack() as stack:
        for job in jobs:
            folder = stack.enter_context(tempfile.TemporaryDirectory(prefix="loupe-derive-"))
            try:
                with engine.connect() as c:
                    path, facts = fetch(c, job.case_id, job.file_uid, job.kind, folder)
                ready.append((job, path, facts))
            except Exception as e:  # noqa: BLE001
                out.append(_fail(engine, job, e))
        if not ready:
            return out
        try:
            got = _transcribe_many([p for _, p, _ in ready])
        except DeriveError as e:
            return out + [_fail(engine, job, e) for job, _, _ in ready]
        except Exception:  # noqa: BLE001
            log.warning("a shared transcription draw of %d files stopped; each is drawn again alone", len(ready))
            with engine.begin() as c:
                for job, _, _ in ready:
                    c.execute(text(
                        "UPDATE phone_derived_texts SET state = 'queued', solo = true, attempts = attempts - 1, "
                        "started_at = NULL WHERE id = :i AND state = 'running' AND started_at = :t"),
                        {"i": job.id, "t": job.started_at})
            return out + [{"id": str(job.id), "state": "queued"} for job, _, _ in ready]
        for (job, path, facts), g in zip(ready, got):
            if isinstance(g, Exception):
                out.append(_fail(engine, job, g))
                continue
            g.update(facts)
            g["duration_seconds"] = _duration(path)
            out.append(_store(engine, job, g))
    return out


def run_pending(engine, limit=1) -> list:
    done = []
    for _ in range(limit):
        job = _claim(engine)
        if job is None:
            break
        more = _claim_more(engine, job, BATCH_FILES - 1)
        done += _run_many(engine, [job] + more) if more else [_run_one(engine, job)]
    return done


_worker = {"thread": None}


def _loop(engine, stop):
    from services.phone import media_auto
    while not stop.is_set():
        # nothing is drawn while a release holds: its checks compare the database before and after
        try:
            if media_auto.held():
                stop.wait(IDLE_SECONDS * 6)
                continue
        except Exception:  # noqa: BLE001
            log.exception("release hold check failed")
        # the automatic pass (lx-mediaauto): queue the next chunk of voice notes, and identify languages, so that
        # every text not in English is translated
        try:
            media_auto.enqueue_step(engine)
        except Exception:  # noqa: BLE001
            log.exception("automatic transcription queue step failed")
        try:
            from services.phone import languages
            languages.step(engine)
        except Exception:  # noqa: BLE001
            log.exception("language identification step failed")
        try:
            busy = run_pending(engine)
        except Exception:  # noqa: BLE001
            log.exception("phone derived text step failed")
            busy = []
        # translations (05 17.5) take turns with readings on this one thread, so one model runs at a time
        try:
            from services.phone import translate
            busy = busy + translate.run_pending(engine)
        except Exception:  # noqa: BLE001
            log.exception("phone translation step failed")
        # the words each finished translation was unsure of (pd-trans), only when nothing else waited this turn
        if not busy:
            try:
                from services.phone import translation_doubts
                busy = busy + translation_doubts.run_pending(engine)
            except Exception:  # noqa: BLE001
                log.exception("translation doubt scoring step failed")
        # image search indexing (05 17.6) takes its turn on the same thread: one draw of images per turn
        try:
            from services.phone import image_search
            busy = busy + image_search.run_pending(engine)
        except Exception:  # noqa: BLE001
            log.exception("phone image indexing step failed")
        # perceptual hashes of pictures in cases with two or more phones (05 11.3 step 3): one draw per turn
        try:
            from services.phone_analysis import perceptual_hash
            busy = busy + perceptual_hash.run_pending(engine)
        except Exception:  # noqa: BLE001
            log.exception("phone perceptual hash step failed")
        stop.wait(0 if busy else IDLE_SECONDS)


def start_worker(engine):
    """The sweep's after-pass hook: starts, once per process, the thread that reads requested media."""
    import threading
    t = _worker["thread"]
    if t is not None and t.is_alive():
        return
    from services.phone import sweep
    stop = sweep._STOP.get("event") or threading.Event()
    _worker["thread"] = threading.Thread(target=_loop, args=(engine, stop), name="phone-derive", daemon=True)
    _worker["thread"].start()


def install():
    from services.phone import sweep
    # started when the sweep starts, not after its first pass: a first pass that re-reads every phone took 9.5 hours
    # on 8 Dec (06:32-16:04) and no voice note or translation was read in that time
    sweep.register_at_start(start_worker)
    sweep.register_after_pass(start_worker)
