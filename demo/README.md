# The recorded UI demos

Three runs of the UI, recorded in Chromium at 1280x720, 25fps, as MPEG program
streams, and one of the benchmark's page as an MP4, all in `recordings/`; plus a
local counterparty for the `http` payment rail (at the end).

| Video | The shopper asks for | Ends on | Sound |
| --- | --- | --- | --- |
| `wwii-books-1944-45.mpg` | *"wwii books about war in Europe 1944-45"* | the four below the top 3, unfolded, the unpriced one last | no |
| `wwii-books-1944-45-with-sound.mpg` | the same | the same | yes |
| `laptops-under-1000.mpg` | *"new laptop below 1000 USD, not too heavy or loud. windows 11 installed"* | the shop page behind the top product's link | no |

Each has a script, `books.py` or `laptops.py`, holding its ten pages and the fake
model's answer; `--script` picks one. A third demo is a module offering the same
five names plus a row in `server.SCRIPTS`.

`benchmark-on-cpu.mp4` (4 min 7 s, narrated in Kokoro's neural voice) is the other
kind: the benchmark's page scoring a real `qwen3:0.6b` in Ollama on four CPU cores,
no GPU, against both references over all three cases, ending on what `ollama ps`
reported throughout ([below](#the-benchmark-on-a-cpu)). Taken with Ollama 0.35.1;
its `qwen3:0.6b` is unsloth's Qwen3-0.6B Q4_K_M GGUF (397 MB) from Docker Hub's
`ai/qwen3`, imported with `ollama create`: Ollama's tag's model, quantised by
unsloth.

## What is real in it

Everything between search and ranking: the real `fetch.condense`,
`clean_products`, `ground`, `deduplicate` and `rank_products`. Both scripts make the
fake model wrong six ways, and the panel shows each caught:

| Log line | What was wrong |
| --- | --- |
| `Discarded 1 result(s) that were pages, not products` | A listicle headline reported as a product |
| `Dropped 1 product(s) absent from the search results` | A name no page mentions |
| `Dropped unsupported figures on 1 product(s)` | A price no page printed -- the card reads "price unknown" |
| `Dropped 1 opinion(s) no page passed on that product` | A verdict nobody wrote |
| `Dropped 1 link(s) to pages that were never searched` | A link to a page the agent never saw |
| `Merged 1 duplicate listing(s)` | One product listed twice, in two currencies |

Not real: `search_web` and `enrich` return the script's pages, the chat model is
scripted, and `GET /api/models` answers from a list. Book titles, authors and
laptop models are real; shops, prices, ratings, reviews and quotes are invented, on
unresolvable `*.example` hosts.

## Why MPEG-2 and not MPEG-1, and why the benchmark is an MP4

1280x720 is outside MPEG-1's constrained parameters, so its streams violate the
system target decoder: silent players cope; one scheduling audio opens nothing.
`VIDEO` in `recording.mjs`, which the shop's recorder uses, states rate and buffer
and uses MPEG-2 in an MPEG-2 program stream: `-f vob`, not `-f mpeg`, whose system
layer is MPEG-1 whatever it carries, so a player reading pack headers (Windows')
plays nothing, though VLC never noticed. Sound is MP2 at 48 kHz stereo, as on a
DVD. The peak rate is 6 Mbit/s over Main Level's 224 KB buffer, since at 3.5 Mbit/s
scrolling a page of text drained it, and `encode` refuses a file when ffmpeg
reports a buffer underflow or overflow, the only notice a lenient player gives.

The three shop recordings are MPEG-2 program streams: byte 4, the first after the
pack start code, is `0x44`, where an MPEG-1 system stream (as they were until
retaken) has `0x21`.

Even so, stock Windows 10 or 11 decodes the MP2 sound but has no MPEG-2 video
decoder, so narration plays over black until Microsoft's MPEG-2 Video Extension is
installed or the file is opened in VLC or mpv; no browser decodes MPEG-2, so GitHub
offers a download at best. Hence the benchmark's recording, meant to be watched, is
H.264 and AAC in an MP4 (`MP4_VIDEO`, `MP4_AUDIO`), which Windows, browsers and
phones play. Re-recording the shop's three that way is a change to `record.mjs`
alone.

## The soundtrack

Chromium records no audio. `record.mjs` writes a *cue* per event (each key, click,
log line, the results landing), and `sound.py` synthesises a WAV of the video's
length from sine waves, muxed in as MP2. A log line that took something away
(`TOOK_SOMETHING_AWAY` matches `Discarded`, `Dropped`, `Merged`) gets a lower,
longer note; `sound.spread` pushes simultaneous lines apart by `LINE_GAP`, and the
mix is limited, not normalised. A `say` cue is a spoken line from `narration.py`,
which `sound.voice_over` lays over the limited mix, ducked to `DUCK` beneath it, so
the limiter never squashes the voice.

## The link at the end

`--follow-link` clicks the top product's name. On the laptops run the fake model
linked it to a shop never searched, so the page opening is the one
`attribute_sources` chose instead. `record.mjs` serves `*.example` itself, from the
page text the pipeline was handed.

## Recording them again

`--pace` scales the scripted delays; at 0.6 no step is silent for more than about a
second.

```powershell
cd ui ; npm install ; npm run build ; cd ..     # server.DEFAULT_UI_DIR wants this

python -m demo.server --script laptops --pace 0.6 --port 8000    # in one terminal
node demo/record.mjs --url http://127.0.0.1:8000 --script laptops --follow-link `
    --out demo/recordings/laptops-under-1000.mpg

python -m demo.server --script books --pace 0.6 --port 8000      # the other one
node demo/record.mjs --url http://127.0.0.1:8000 --script books `
    --out demo/recordings/wwii-books-1944-45.mpg

python -m demo.server --script books --pace 0.45 --port 8000     # and the third
node demo/record.mjs --url http://127.0.0.1:8000 --script books --sound `
    --out demo/recordings/wwii-books-1944-45-with-sound.mpg
```

Pass the same `--script` to both: the server searches that fabricated web, and the
recorder reads the request and shop pages from it; `--request` types something
else. The recorder prints length and cue count. A budget in the request goes with
the one press, named beside it
([ADR-0094](../docs/adr/0094-apply-a-bound-the-request-states-where-the-shopper-sees-it.md)).

Start a fresh `demo.server` per take: it keeps runs out of the shopper's cache, in
a directory deleted on Ctrl-C, but a second run on one server shows what moved
since the first.

`record.mjs` needs Playwright (local or global), Python on PATH, and an ffmpeg with
the `mpeg` muxer and the `mpeg2video` and `mp2` encoders. Playwright's own ffmpeg
has none, so a system one is preferred; `--ffmpeg` names another.

## The benchmark, on a CPU

`benchmark.mjs` films the benchmark's page (`python -m benchmark.server`,
[ADR-0070](../docs/adr/0070-compare-local-models-and-give-the-comparison-a-page.md))
comparing real Ollama models with the two references, narrating -- the page, the
server and its models, the references, the cases, the run, the standings, one model
opened, how a run is scored -- and captioning each line as it is said.

```powershell
ollama pull qwen3:0.6b
$env:CUDA_VISIBLE_DEVICES = "-1" ; $env:LLAMA_ARG_NO_REPACK = "1"
ollama serve                                           # one terminal: no GPU
$env:BUY_AGENT_CACHE_DIR = "$env:TEMP\benchmark-demo"   # another: an empty board
python -m benchmark.server
node demo/benchmark.mjs --models qwen3:0.6b --out demo/recordings/benchmark-on-cpu.mp4
```

It shows the models running **on the CPU only**, and checks it. The benchmark
sends no `num_gpu`, so layer placement is Ollama's; hiding the GPUs
(`CUDA_VISIBLE_DEVICES=-1`, or `HIP_VISIBLE_DEVICES=-1` on AMD) keeps them off one.
On a Xeon with AMX, llama.cpp also repacks weights into a buffer for the CPU's
matrix units, which Ollama (0.35) counts as GPU memory like every non-host buffer:
`ollama ps` reads `84%/16% CPU/GPU` with no GPU. `LLAMA_ARG_NO_REPACK=1`
(llama.cpp's `--no-repack`) keeps them in RAM at no measurable cost on
`qwen3:0.6b`. The recorder polls Ollama's `/api/ps` every second, shows it in a
corner, and refuses a take where any model had GPU memory; the last card states
what it saw.

- `--models` is a comma-separated list, each pulled; `--cases` narrows the three
  (`headphones,laptops,espresso`).
- A model on a CPU takes minutes. Where it is only working and nothing is said, the
  video runs `--fast-forward` times faster (default 8; 1 never), badged; the page's
  clock keeps real time, and the soundtrack follows the picture.
- The voice is `narration.py`'s:
  [Kokoro](https://github.com/thewh1teagle/kokoro-onnx), a neural voice
  (`af_heart`, slightly slowed), if installed, else SVOX Pico (`pico2wave`, in
  Debian and Ubuntu's `libttspico-utils`), else `espeak-ng`. Kokoro is
  `pip install kokoro-onnx soundfile` into the recorder's Python, plus
  `kokoro-v1.0.onnx` and `voices-v1.0.bin` from its `model-files-v1.0` release in
  `~/.cache/kokoro-onnx` (`$KOKORO_DIR` moves it, `$KOKORO_VOICE` picks another
  voice). On a CPU the model competes with, it takes seconds a line, so the recorder
  cuts synthesis time out of the video (the page's clock jumps by that much) and
  waits for each line to end before the next step.
- It writes H.264 at CRF 22 with AAC (`MP4_VIDEO`, `MP4_AUDIO` in `recording.mjs`),
  needing an ffmpeg with `libx264`. Minutes of a mostly still page came to 103 MB as
  the shop's MPEG-2 (over GitHub's file limit), 48 MB as MPEG-2 at 1.2 Mbit/s, and
  13 MB this way, sharper than either.
- It refuses a board already holding runs, whose standings would not be this run's;
  `--clear` forgets them. `--url` and `--ollama` move the two addresses.

## The README's pictures

`screenshot.mjs` takes `docs/ui.png` (the form, settings open) and, given
`--script`, `docs/results.png` (the top 3, after one press, which sends along a
budget the request names):

```powershell
python -m demo.server --pace 0 --port 8000        # in one terminal
node demo/screenshot.mjs --out docs/ui.png        # in the other

python -m demo.server --script laptops --pace 0 --port 8000
node demo/screenshot.mjs --script laptops --out docs/results.png
```

It needs `demo.server` for the model dropdown and pill, clips to the card so the
picture grows with the form, and renders at twice the CSS width; `--url`,
`--width`, `--scale` and `--request` move the rest.

`docs/benchmark.png` is a frame of `benchmark-on-cpu.mp4`, so its numbers are that
real run's: at 2:51.6, between two spoken lines, cropped to the Standings card down
to its table's bottom, leaving out the `ollama ps` box and the board's path:

```powershell
ffmpeg -ss 171.6 -i demo/recordings/benchmark-on-cpu.mp4 -frames:v 1 `
    -vf "format=rgb24,crop=1098:322:91:267" -pred mixed docs/benchmark.png
```

`format=rgb24` comes first because a 4:2:0 frame crops on even offsets only. A new
take moves the frame and crop.

## A merchant for the `http` rail

`merchant.py` answers the two requests `--rail http` makes. It needs the AP2 SDK
and nothing else.

```powershell
python -m demo.merchant --once        # the whole round trip, in one process
```

`--once` makes a throwaway key, starts the merchant on a free port, buys a made-up
cart through the real `payment.pay_for` and `http` rail, then presents two
authorisations it must refuse (another amount, an already-paid checkout), exiting 1
if either is accepted. As a server:

```powershell
$env:BUY_AGENT_AP2_KEY = "agent-key.pem"    # the agent's key; the merchant reads its public half
python -m demo.merchant                     # on 127.0.0.1:8765
python -m buy_agent "headphones" --pay --rail http --merchant-url http://127.0.0.1:8765
```

Without a model, run `python -m demo.server --script laptops` from a shell with the
same key, tick **Offer to pay for what it finds**, choose the HTTP endpoint rail,
give the merchant's address as **Payment endpoint**, and press Pay.

The contract is this project's, not AP2's:

| Request | Body | Answer |
| --- | --- | --- |
| `POST /checkout` | `{"checkout": <the cart as AP2's checkout document>}` | `{"checkout_jwt": <that document, signed by the merchant>, "nonce": <a challenge>}` |
| `POST /payment` | `{"transaction_id", "checkout_mandate", "payment_mandate"}` | `{"paid": true, "detail": ...}`, or `false` and why |

A payment is accepted only when it names an unpresented checkout this merchant
signed, the Checkout Mandate verifies against the agent's key carrying that
checkout and hash, and the Payment Mandate verifies with the checkout's
transaction, amount, currency and payee. Verification uses the AP2 SDK, never
`buy_agent.mandates`. With `--mandate` (or `$BUY_AGENT_AP2_MANDATE`) it expects a
chain from the shopper's open mandate, answering its nonce, within its
constraints. A decline is `"paid": false`; a malformed request a 400. Nothing is
ever charged.

Nothing here is imported, collected by pytest, or copied into the image.
