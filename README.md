# StateGuard

**Find the shortest sequence of payment events that makes your backend deliver twice, or take the money and deliver nothing.**

StateGuard runs your real FastAPI app on your machine and plays Razorpay at it: webhooks, browser callbacks, retries, duplicates, forgeries, crashes and overlapping requests. It watches the one function that hands over what the customer paid for, and reports the shortest history that breaks it.

![Replay of a failing sequence: a captured webhook and the browser callback each issue a ticket for the same payment](docs/images/stateguard-replay.png)

## The fix that looked right

The [example app](examples/ticketing_merchant) sells tickets. Its first version checks for duplicate webhooks too late, so a repeated webhook issues a second ticket. The obvious fix is to claim each event before issuing the ticket. That fix passes all eight of StateGuard's original scenarios.

It is still broken, in two steps, two different ways:

| What happens | Result |
|---|---|
| The webhook arrives, then the customer's browser returns from Checkout | Two tickets for one payment |
| The worker dies while issuing the ticket, then Razorpay redelivers the event | Paid, no ticket. The retry looks like a duplicate |

```text
$ stateguard explore . --depth 3

StateGuard exploration: COUNTEREXAMPLE_FOUND
sequences_tried: 4 of 33 (up to 3 deliveries)
counterexample (2 deliveries, shortest): value was delivered 2 times for one payment
  1. Razorpay delivers payment.captured
  2. the customer's browser returns from Checkout
```

The version that holds claims the payment and issues the ticket in one database transaction. StateGuard tried all 88 sequences of up to four deliveries and found no failure. In 11 of them the planned fault had nothing to act on, because the ticket was already issued.

## How it works

```mermaid
flowchart LR
    A[Your repository] --> B[Payment<br/>Safety Graph]
    B --> C[You confirm what<br/>delivers value]
    C --> D[Named scenarios<br/>SG-01 to SG-11]
    C --> E[Sequence explorer]
    D --> F[Real worker processes<br/>with traced functions]
    E --> F
    F --> G[Deterministic verdict]
    G --> H[CLI, dashboard, CI]
```

- **Reads the code first.** Static analysis finds the webhook, the callback, the signature checks, the state changes and the path to the function that delivers value. Each fact keeps its source location.
- **Runs the real app.** Each sequence gets fresh worker processes on loopback. StateGuard signs its own requests with test secrets, so no Razorpay account or live money is involved.
- **Breaks it at the exact moment.** It traces the fulfilment function inside the running interpreter. It can kill the process as that function starts, or hold it there while a second worker receives the duplicate. The overlap is caused and proven, not left to timing luck.
- **Searches shortest first.** Every valid sequence up to the chosen depth is tried in order of length, so the first failure is the shortest. A search that runs out of time says `INCOMPLETE`, never pass.
- **Replays what happened.** The dashboard streams progress while it runs, then steps through the recorded events next to the source lines that ran.

## Does it work?

The [benchmark](benchmarks/reliability) uses small FastAPI merchants with one seeded bug each, plus correct ones. A separate program proves every label without using StateGuard, and the merchants and pass gates were committed before the first run.

| Fair tests: merchants StateGuard had never seen | Bugs found | False positives |
|---|---|---|
| First version, 25 merchants | 1 of 17 | 0 of 8 |
| After the first round of fixes, 9 new merchants | 2 of 6 | 0 of 3 |
| **After the last fix, 12 new merchants** | **5 of 8** | **0 of 4** |

- On the last set, the eight original scenarios alone found 2 of the 8 bugs. The new scenarios and the explorer found 3 more.
- It missed the 90% detection gate set in advance. The misses come from code it could not read, such as event handlers picked from a dictionary.
- No correct merchant has been blamed in any run.
- On the 25 merchants used to improve the engine it now finds 13 of 17. That is not a fair test, and three of those bugs need faults it does not simulate.
- The merchants are small and were written by this project, so expect different numbers on real code.

[Every run and every miss](benchmarks/reliability/README.md#every-run-so-far) is kept.

## Try it

You need Python 3.11 and [`uv`](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Driv1216/StateGuard.git && cd StateGuard && uv sync --extra managed-fastapi
```

Open the dashboard on the fix that looked right, already set up in a temporary copy:

```bash
uv run python scripts/serve_demo.py naive_fix
```

Go to <http://127.0.0.1:8765/explorer> and choose **Explore**. Use `vulnerable` or `hardened` in place of `naive_fix` for the other versions.

### On your own app

StateGuard needs a `stateguard.yaml` ([example](examples/ticketing_merchant/stateguard.yaml)) and your app's packages installed in the same environment. Then tell it two things it must not guess.

Which function delivers what the customer paid for:

```bash
uv run stateguard semantics confirm /path/to/repo --symbol app.domain.mint_admission_pass
```

And how your business works:

```bash
uv run stateguard policy confirm /path/to/repo --fulfilment CAPTURE_REQUIRED --crash-recovery WEBHOOK_REDELIVERY --worker-deployment MULTIPLE_WORKERS
```

Then test it:

```bash
uv run stateguard verify /path/to/repo
```

```bash
uv run stateguard explore /path/to/repo --depth 4
```

If your fulfilment function safely ignores repeats, give StateGuard a function that counts what was delivered for a payment ID. Verdicts then use that count instead of the number of calls:

```bash
uv run stateguard semantics probe /path/to/repo --symbol app.domain.admission_passes_for
```

## Scenarios

| Scenario | What is checked |
|---|---|
| SG-01 Normal capture | A normal payment delivers value exactly once |
| SG-02 Duplicate webhook | The same event twice delivers once |
| SG-03 Acknowledgement retry | A retry after a failed response delivers nothing extra |
| SG-04 Out-of-order event | An older `payment.authorized` adds nothing and does not undo the paid state |
| SG-05 Forged webhook | A bad signature changes nothing |
| SG-06 Tampered callback | A callback with the wrong order or signature is not trusted |
| SG-07 Lost callback | The webhook alone is enough |
| SG-08 Late authorisation | Late payments follow the policy you confirmed |
| SG-09 Callback and webhook | Both arriving, in either order, deliver once |
| SG-10 Crash mid-fulfilment | Redelivery after a crash still delivers |
| SG-11 Overlapping duplicate | A duplicate on a second worker mid-fulfilment adds nothing |

SG-10 and SG-11 run only after you confirm that webhook redelivery is your recovery path and that you run several workers.

## What a verdict means

```text
VERIFIED PASS · VERIFIED FAIL · STATIC WARNING · NEEDS INPUT · UNVERIFIED · NOT APPLICABLE
```

Only observed behavior of the running app can produce a pass or a fail. Missing evidence, an unanswered question or a crashed harness is never shown as a pass. Evidence is graded from `E0` (found in source) through `E3` (executed and observed) to `E4` (also matched to a real Razorpay Test Mode payment).

**AI never decides a verdict.** A model may suggest which function delivers value, explain a proven failure or draft a patch. You confirm the first, and only a fresh run can show that a patch works. An early experiment on letting AI pick the function alone ended in a [`NO_GO`](spike-test), which is why you are asked.

## In CI

```bash
uv run stateguard ci init /path/to/repo
```

This writes a GitHub Actions workflow that tests each pull request and adds the result to its summary. It uses this repository as the action:

```yaml
- uses: Driv1216/StateGuard@v0.1.0
  with:
    project: .
    requirements: requirements.txt
    explore-depth: "3"
```

| Exit code | `verify --ci` | `explore --ci` |
|---:|---|---|
| 0 | Every required check passed | No failure in any sequence tried |
| 1 | A proven failure | A failing sequence was found |
| 2 | Something required was not proven | The search did not finish |
| 3 | Usage or tool error | Usage or tool error |

## Optional Razorpay Test Mode grounding

An existing captured Test Mode Payment and its linked paid Order can strengthen one already
successful SG-01 check from E3 to `E4 RAZORPAY GROUNDED`:

```console
uv run stateguard verify /path/to/repo \
  --razorpay-test-payment-id-env RAZORPAY_PAYMENT_ID \
  --razorpay-test-key-id-env RAZORPAY_KEY_ID \
  --razorpay-test-key-secret-env RAZORPAY_KEY_SECRET
```

StateGuard accepts **environment-variable names**, not credential values. It rejects Live or unknown
key modes before network access, fetches without mutating either resource, and persists only
sanitized fingerprints.

E4 means **Test Mode resource-profile grounding**. It does not claim evidence of Razorpay webhook
delivery, signature verification, retries, duplicates, or provider execution. If provider evidence
is unavailable, the ordinary E3 result and CI truth remain unchanged.

## Limits

- Python 3.11 and FastAPI 0.141 only, with Razorpay Standard Checkout and payment webhooks.
- Code it cannot follow is reported as unverified. Known cases are event handlers picked from a dictionary and callback checks inside a dependency.
- Crashes happen as the fulfilment function starts, not at every line inside it. Restarts, clock changes and overlaps within one async process are not simulated.
- "No failure found" covers the sequences tried and nothing more.
- It runs your code locally. It is not a sandbox, never touches production and uses no live money.

## Configuration

`stateguard.yaml` contains typed project, analysis, provider, policy, and runtime metadata. Provider
credentials are always referenced by environment-variable name; secret values must never be stored
in the file.

```yaml
schema_version: 2
project:
  id: sgproj_0123456789abcdef0123456789abcdef
  source_root: .
  framework: fastapi
  app_target: app.main:app
analysis:
  include: ["**/*.py"]
  exclude: [".venv/**", ".git/**", ".stateguard/**"]
ai:
  provider: gemini
  model: your-structured-output-model
  api_key_env: GEMINI_API_KEY
runtime:
  mode: static
```

Use `provider: openai-compatible` with an HTTPS `base_url` for a compatible Chat Completions
endpoint. Configure runtime and policy through the CLI/dashboard so generated authority
fingerprints stay consistent with the analyzed source.

Managed runtime secrets follow an explicit host-to-child mapping. Only names enter configuration or
authority fingerprints; secret values and request signatures are excluded from persisted artifacts
and diagnostics. Missing mappings fail closed as `UNVERIFIED`.

See [`docs/RUNTIME_CAPABILITY.md`](docs/RUNTIME_CAPABILITY.md) for lifecycle facts, tested runtime
compatibility, target safety boundaries, and managed/BYO/static configuration modes.

## Architecture

- **Engine:** Python, with typed and fingerprinted Pydantic contracts. Runs are stored as immutable JSON in `.stateguard/`.
- **Local server:** Python's standard library only, so it never clashes with your app's FastAPI version. It binds to loopback and checks host and origin.
- **Jobs:** one background job at a time, stored in SQLite. Progress streams over server-sent events and resumes after a dropped connection.
- **Dashboard:** React 19 and TypeScript, shipped inside the Python package.

More detail: [product decisions](docs/STATEGUARD_CONTEXT.md), [current state](docs/CURRENT_STATE.md), [runtime](docs/RUNTIME_CAPABILITY.md).

## Development

```bash
uv sync --all-groups --all-extras && uv run pytest && uv run ruff check src tests benchmarks scripts && uv run mypy
```

```bash
cd dashboard && npm ci && npm test && npm run build && npx playwright install chromium && npm run e2e
```

`uv run python scripts/record_demo.py` records the read-only demo again, and `npm run build:recorded` builds it.
