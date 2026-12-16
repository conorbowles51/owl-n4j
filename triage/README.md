# Local triage

Reads disk images read-only, lists every file, sets aside known system files and exact duplicates, orders the rest
and hands it to local models. Every file keeps a plain reason for where it went, and nothing leaves the machine.

| | |
|---|---|
| `SCHEMA.md` | The run database that every stage shares |
| `BUNDLE.md` | The bundle that Loupe imports |
| `READERS.md` | How another kind of collection (a wiretap, a video folder) plugs in |
| `loupe_triage/` | Intake, listing, recovery, cuts, text, order, report and bundle |

## Run it
```
docker build -f triage/Dockerfile -t loupe-triage:1.0.0 .          # from the repo root

docker run --rm --network none -v <images>:/evidence:ro -v <known hashes>:/known:ro -v <work>:/work loupe-triage:1.0.0 \
  run --out /work/run1 --image /evidence/laptop.E01 --image /evidence/usb.E01 --known /known --brief /work/brief.yaml --operator "A. Person"
```
Then the model stages (`triage/models/`) read `run1/run.db`, and:
```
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
  --entrypoint python3 loupe-triage:1.0.0 -m pytest -q -p no:cacheprovider /code/triage/tests
```
