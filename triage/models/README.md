# The models that read and rank

Every model runs on the machine itself. No image here fetches anything when it runs.

| Role | Client's machine (`models.rocm.yaml`) | Our server, no card (`models.cpu.yaml`) | Runs in |
|---|---|---|---|
| Judge: every file against the brief | qwen3:30b-a3b | qwen3:4b | Ollama, card 0 |
| Summary | qwen3:30b-a3b | qwen3:4b | Ollama, card 0 |
| Meaning search | bge-m3 | bge-m3 | Ollama, card 0 |
| Pictures and video stills | qwen2.5vl:7b | qwen3-vl:2b-instruct | Ollama, card 1 |
| Scanned pages | qwen2.5vl:32b | qwen3-vl:2b-instruct | Ollama, card 1 |
| Speech | Whisper large-v3-turbo, Silero VAD | Whisper small, Silero VAD | whisper.cpp, card 1 (Vulkan) |
| Printed words, objects, people, picture search, sounds | `triage/vision` | `triage/vision` | processors |

Each model is pinned by its full digest. A server that holds another file under the same name is refused.
`loupe_models check` says which role is ready and why one is not.

## How the queue is ordered

1. Meaning search compares every file with the brief and with each of its sentences.
2. First look: the judge names the link between one file and the brief. Its own probabilities say how sure it is.
3. Second look, for files with a link: the judge writes what the file says and what the brief says about the same thing,
   names the link again without being told its first answer, and gives a reason and a quote. Both looks count the same.
4. Score = 0.7 × how sure the judge is of a link + 0.2 × place in the meaning search + 0.1 × facts (dated in the time of
   the events, words of the brief found in it).

A quote is shown only when its words are in the file. A file no model could read keeps a place and says why.

## What is stored with a reading

Model, digest, prompt version, settings (temperature 0, seed 7), start and end time, and a hash of all of it with the
file. The same file with the same settings is never read twice. A changed setting makes a new reading and keeps the old.

## Files here

| File | Use |
|---|---|
| `docker-compose.cpu.yml` | the shared servers on our own server |
| `docker-compose.rocm.yml`, `ollama-cards.sh` | running the model servers without the rest of Loupe |
| `benchmark.sh` | times every role on the practice drives, for the preflight |
| `ollama-cpu/`, `whisper/` | the server images |
| `package/` | the images with model files inside, and the test that they send nothing out |

On one Ollama server every caller has to send the same `num_ctx` for a model, and `num_thread` only if all of them do.
Otherwise Ollama loads the model again at each change.

Small models sometimes answer with the instruction itself: of 166 pictures read by `qwen3-vl:2b-instruct`, 88 came back with "the words and
numbers in the picture, copied exactly, or an empty string" as the words in the picture. Such a value is set aside before it is stored
(`prompts.set_aside`), kept in the reading under `repeated_instruction`, and never judged, quoted or searched. It means that the model named no
words, not that the picture holds none. A description, summary or reason that repeats the instruction is asked for once more, then listed as failed.

Our CPU server gives each model one thread. On `qwen3-vl:2b-instruct`, in turns at a load of 58 to 142, one thread wrote 3.6 tokens a second and
three wrote 1.9; both read about 14 (medians of 9 and 6 probes).
