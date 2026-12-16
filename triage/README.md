# Local triage

Reads disk images read-only, lists every file, sets aside known system files and exact duplicates, orders the rest
and hands it to local models. Every file keeps a plain reason for where it went, and nothing leaves the machine.

| | |
|---|---|
| `SCHEMA.md` | The run database that every stage shares |
| `BUNDLE.md` | The bundle that Loupe imports |
| `READERS.md` | How another kind of collection (a wiretap, a video folder) plugs in |
| `loupe_models/`, `models/` | Reading and ranking with local models |
| `autopsy/` | Autopsy for opening the same images by hand |
| `loupe_triage/` | Intake, listing, recovery, cuts, text, order, report and bundle |

## Run it
```
LICENCE=off triage/build.sh loupe-triage:dev       # for our own tests; the image that ships: see build.sh

docker run --rm --network none -v <images>:/evidence:ro -v <known hashes>:/known:ro -v <work>:/work loupe-triage:dev \
  run --out /work/run1 --image /evidence/laptop.E01 --image /evidence/usb.E01 --known /known --brief /work/brief.yaml --operator "A. Person"
```
Then, with the model servers on the same network and `LOUPE_MODELS` naming `models/models.<profile>.yaml`:
```
... list   --out /work/run1                        the files for Loupe's own reader: documents/list.jsonl
    python -m app.read_file --list /work/run1/documents/list.jsonl       in Loupe's engine image, /work mounted at the same path
... read   --out /work/run1                        takes the reader's documents and reads what is left
... rank   --out /work/run1                        the three groups
... report --out /work/run1                        report/review.html and report/files.csv
... send   --out /work/run1 --top 50               a bundle for Loupe; or --pick selection.json, --folder, --name, --from, --to, --device, --like
... order  --out /work/run1 --brief other.yaml     another brief, without reading the disks again
... verify --out /work/run1                        hash the images again; check the log and the counts
```
A stopped run continues when the same command is given again.

## Test it
```
sudo python3 triage/tests/make_fixture.py /tmp/fixture
docker run --rm --network none -e TRIAGE_FIXTURE=/fixture -e PYTHONPATH=/code/triage:/code/backend -v $PWD:/code:ro -v /tmp/fixture:/fixture:ro \
  --entrypoint python3 loupe-triage:dev -m pytest -q -p no:cacheprovider /code/triage/tests
```
