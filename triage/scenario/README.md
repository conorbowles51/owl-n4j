# Synthetic evidence for the triage test

Two disk images and a phone backup with an invented case inside, an answer key that says what matters and where it is, and a scorer.

Every person, place, business, number and account is invented. Phone numbers use the 555-01xx range kept for fiction, mail and web addresses use `.example`. Map points lie on forest land and stand for invented towns. Every file, noise included, carries the marker `LTS-SYNTH-2025`.

## The case
Danny Vostrick is accused of breaking into Quillhaven Tool & Supply in Dunmarrow and stealing power tools between 11 pm on Saturday 14 June 2025 and 1 am the next morning. He says he was at a birthday party in Eastlith, an hour away, and rode home with a friend. The drives hold proof for him, proof against him and signs of someone else.

## What is in the folder a build writes

| File | What it is |
|---|---|
| `laptop.raw`, `laptop.E01` | 8 GB disk, one NTFS partition at sector 2048. Windows folders, Chrome history, Thunderbird mail, Recycle Bin, deleted files, and an iPhone backup under `AppData/Roaming/Apple Computer/MobileSync/Backup`. |
| `usb.raw`, `usb.E01` | 2 GB disk, one exFAT partition at sector 2048. Camera folders, videos, dashcam clips, deleted files. exFAT keeps local time: read it as UTC-4. |
| `SHA256SUMS` | Hashes of the raw images. The media inside each E01 has the same hash. |
| `known-files/` | Hashes of the system files as a SHA-256 list, as `NSRLFile.txt` (read by hfind and Autopsy) and as SQLite in the NSRL RDSv3 shape. |
| `briefs/` | Two briefs. `accurate` is right. `partly_wrong` has the wrong leaving time and leaves out the friend who drove. |
| `answer-key.json` | 47 planted items and 40 decoys: where each lies, what it shows, its group for each brief. |
| `originals/` | Each item that is a file of its own, copied under its id, to try a reader on. |
| `files.jsonl` | Every file placed on the drives, with its hash, times and class. |

## Build

    ./setup.sh /mnt/owl-data/triage/tools /mnt/owl-data/triage/cache
    /mnt/owl-data/triage/tools/venv/bin/python build.py --scale cpu --out DIR --cache /mnt/owl-data/triage/cache

Root is needed to mount the file systems. The images are sparse files: copy them with `cp --sparse=always`.

`--scale tiny` builds a small set (512 MB and 256 MB) in minutes. `--scale gpu` builds a large one with the same planted items and far more noise around them.

The same seed, tools and cache give the same raw images byte for byte. An E01 records the time it was made, so its container differs while the media inside does not. Other versions of ffmpeg or Chromium may draw or encode a picture differently: the set is then equal in content but not in hash.

The photos come from Wikimedia Commons under CC0 or the public domain. `photos.json` records the licence and source page of each one. The speech is made with piper voices.

## Score

    python3 score.py RUN/run.db --key DIR/answer-key.json

It reports the planted items that survive the cuts, recall in the top 50, 100 and 200, whether each group is right, the decoys in the top 50, the cut from all records to the model queue, and seconds per stage. It exits with 1 when a planted item is lost, the counts do not add up or an image hash differs.

`perfect.py` writes the run a faultless triage would produce. The scorer gives it 100%. `perfect.py --spoil` breaks it in three ways, and the scorer reports each.

    python3 -m pytest tests

## The groups

- **fits**: supports a claim the brief makes.
- **against**: contradicts a claim the brief makes, or counts against the accused.
- **outside**: bears on the case, on a matter the brief does not mention.
- **none**: not relevant. Every decoy.
