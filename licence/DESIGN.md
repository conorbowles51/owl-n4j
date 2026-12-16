# Loupe licences: design

Loupe and the triage tool run on a client's machine only with a licence we issued for that machine, until a date we set.

## Parts

| Part | Where | What it does |
|---|---|---|
| Client package | `backend/loupe_licence/` | Reads and verifies the licence and lease; the check points; the renewal agent; the command line. Needs only `cryptography`. The backend imports it directly, the evidence engine through `/backend` on its path, and the triage image copies the folder. |
| Activation server | `licence/server/` | Issues, renews and revokes. SQLite database, HTTPS, rate limit, audit log, admin command. |
| Hardening step | `licence/tools/harden.py` | Run while a shipped image is built: turns enforcement on, builds in the public keys and the server's certificate, compiles the package to native modules, signs the file list. |

## Enforcement is set when an image is built, never by a setting

`loupe_licence/_build.py` in the repo says `ENFORCED = False`, so the live site and the tests run as before. `harden.py`
writes `ENFORCED = True` and compiles it. No environment variable, file or database row turns enforcement off: such a
switch would be the bypass. Consequence: an image that skips `harden.py` is unlicensed, so the image check
(`harden.py --verify`) must pass before an image is saved.

## Documents

Both are JSON, `{"body": {...}, "key_id", "signature"}`. The signature is Ed25519 over `type + "\n" + canonical JSON`, so
a lease can never be presented as a licence.

- **Licence:** `licence_id, holder, machine{part: hash}, issued, not_before, expires, features[], lease_hours`.
- **Lease:** `licence_id, lease_id, server_time, expires, nonce, revoked`. `expires` never passes the licence's own.

Times are UTC seconds.

## Machine fingerprint

Parts: `/etc/machine-id`, the board's product UUID, the CPU model, the GPUs' unique ids, the system disk's serial. Each is
hashed with the licence id, so the server holds no raw serial number. At least three parts must be readable at activation,
one of them other than the CPU model. One part may later change or become unreadable; two lock. `/sys` shows a container
the host's board, GPUs and disks; `/etc/machine-id` is mounted read-only at `/run/loupe-host/machine-id`.

## Activation and leases

1. `loupe-licence issue` on the server prints a single-use code, valid for 7 days (160 random bits; the database keeps
   only its hash).
2. `python -m loupe_licence activate CODE` on the client's machine sends the code, the part hashes and a nonce. The server binds the machine, and returns the
   licence and first lease. A used code is refused, except that the same machine may repeat it for an hour, so a lost
   reply does not cost a new code.
3. The agent renews every 6 hours. Default lease: 72 hours. A reply must carry the request's nonce.
4. Revoking makes the next reply a signed lease with `revoked: true`, which locks at once; with the network cut, the last
   lease runs out.

A machine with no internet uses files: `request` writes the request, the admin command answers it, `install` loads the
answer.

**A check-in carries** licence id, part hashes, nonce, software version and the number of days since activation. The
request is built from a fixed list of fields, and the server refuses any other field.

## Clock

The highest time seen is kept in several places, each tied to the current lease. Local time more than 10 minutes below
it, or below the lease's `server_time`, locks. A newer lease replaces the records, so a clock once set forward by mistake
is repaired by one check-in. If every record is missing while a lease exists, the system locks until a check-in.

## Check points

Each point is its own module in `loupe_licence/points/` and calls `require()`, which raises `LicenceLocked(code, message)`.
In the repo they share `_core.py`. `harden.py` copies the whole verifier and the public key into each point before
compiling, so a shipped point depends on no other and patching one leaves the rest in force.

| Point | Called from |
|---|---|
| `startup` | backend start, before background loops; the engine's start |
| `api` | every backend request and every engine request (HTTP 423 with the reason) |
| `processing` | `evidence_engine_client` |
| `models` | text, vision and embedding calls in the backend |
| `search` | case search and meaning search |
| `exports` | case and report exports |
| `agent` | each agent run and each tool call |
| `worker` | every engine job, and the engine's model calls |
| `triage` | the triage tool's start and each stage |

While locked, the backend serves only the locked screen and starts no background work; once a licence is valid it stops,
and its service manager starts it in full. Engine workers wait in the same way.

Open when locked: health, `GET /api/licence/status`, and nothing else. A locked Loupe leaves case data untouched, and jobs
wait; they are not marked failed. A file being read at the moment of the lock stops at its next model call and can be
retried. With the feature `export_after_expiry` (off by default) the case export stays open after
expiry, though not after a revocation.

## Keys

The licence key and a separate release key (which signs the shipped file list) are root-only files on our server, outside
every repo and image. Cloud KMS was checked on 16 Dec 2026: this server's access scopes do not include it. Adding the
scope reverses this decision. The service runs as an unprivileged user and receives the key from systemd.

## Limit

A person with admin rights on the machine can, with enough effort, patch any software it runs. This design stops forging
and copying, makes the time limit hard to escape, and makes removing the checks slow. It does not make that impossible.

## Building an image

`licence/tools/values.py` writes the public values file; it holds no secret. In the Dockerfile, after the code is copied
and while a compiler is present:

```
COPY licence/tools/harden.py /tmp/harden.py
COPY licence-values.json /tmp/values.json
RUN pip install cython==3.2.4 setuptools && python /tmp/harden.py build --package /app/loupe_licence --values /tmp/values.json
RUN --mount=type=secret,id=release_key python /tmp/harden.py seal --package /app/loupe_licence \
      --values /tmp/values.json --key /run/secrets/release_key --file <the compiled files that call a check point>
RUN python /tmp/harden.py verify --package /app/loupe_licence && rm /tmp/harden.py /tmp/values.json
```

`docker build --secret id=release_key,src=/root/.config/loupe-licence/release.key` passes the key without storing it in
a layer. The list holds paths relative to the package, so the tree may be copied elsewhere as a whole. `seal` must run last: a file changed after it locks Loupe. Compile the files that call a check point too
(`build --compile FILE ...`), because a call left in readable source can be deleted with an editor.
