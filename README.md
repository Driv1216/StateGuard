# StateGuard

**Your customer paid once. Did they get what they paid for, exactly once?**

StateGuard tests the part of a Razorpay integration that's hard to test by hand: what happens when a webhook arrives twice, the browser gets there first, or your server dies halfway through an order. It runs your real FastAPI app on your own machine, puts it through those situations, and shows you the shortest one that goes wrong.

![StateGuard replaying a failure step by step: the webhook issues a ticket, then the customer's browser returns and issues a second one](docs/images/stateguard-replay.png)

*One payment, two tickets. StateGuard replays each step next to the code that ran. [Try the recorded demo](https://driv1216.github.io/StateGuard/).*

## Why it exists

Taking a payment is the easy part. The trouble starts afterwards:

- Razorpay can send the same webhook more than once.
- The webhook and the customer's browser can both tell you about the same payment, in either order.
- A server can crash after recording a payment but before delivering the order.
- Two servers can pick up the same payment at the same moment.

Get one of these wrong and you either give away orders for free or take someone's money and send nothing. Code like this usually looks fine in review, and it works every time you try it yourself.

## A fix that looked right

Our [example app](examples/ticketing_merchant) sells event tickets. The first version had a common bug: a repeated webhook issued a second ticket. So we made the obvious fix and remembered which webhooks had already been handled.

The repeated webhook was no longer a problem, and all eight of the checks StateGuard had at the time passed. Then we let it search for combinations, and it found two ways to break the "fixed" version, each just two steps long:

| What happens | What the customer gets |
|---|---|
| The webhook arrives, then the customer's browser returns from checkout | Two tickets for one payment |
| The server crashes while issuing the ticket, then Razorpay sends the webhook again | No ticket, because the retry looks like a duplicate |

The version that holds up records the payment and issues the ticket together, in one database transaction. StateGuard tried all 88 sequences of up to four deliveries and none of them broke it. (In 11 of them the planned crash or overlap never came up, because the ticket had already been issued.)

## What you get

- **The shortest way to reproduce the bug.** It tries short sequences first, so you get "webhook, then browser return" instead of a long log to dig through.
- **A replay you can step through.** Watch each request, crash and delivery in order, next to the lines of your code that ran.
- **Crashes and races on demand.** StateGuard stops your app just as it starts to fulfil an order, or holds it there while a duplicate arrives. You don't have to get lucky with timing.
- **A check on every pull request.** The same tests run in GitHub Actions, so a payment bug can show up before it's merged.
- **No real money.** Everything runs locally with test secrets. You don't need a Razorpay account.

## Try it

The quickest look is the [recorded demo](https://driv1216.github.io/StateGuard/). It's read-only and shows real runs of the ticket shop, with nothing to install.

To run it yourself, you need Python 3.11 and [`uv`](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Driv1216/StateGuard.git && cd StateGuard && uv sync --extra managed-fastapi
```

Start the dashboard with the "fixed" ticket shop:

```bash
uv run python scripts/serve_demo.py naive_fix
```

Open <http://127.0.0.1:8765/explorer> and choose **Explore**. When it finds the failure, press **Play** to watch it happen.

To compare, run it again with `vulnerable` (the original bug) or `hardened` (the version that holds up).

## Use it on your own app

StateGuard works with FastAPI apps that use Razorpay Standard Checkout and payment webhooks. Install your app's packages in the same environment as StateGuard, then follow these steps.

**1. Describe your app.** Add a `stateguard.yaml` to your project:

```yaml
schema_version: 2
project:
  id: sgproj_0123456789abcdef0123456789abcdef  # sgproj_ plus any 32 hex characters
  source_root: .
  framework: fastapi
  app_target: app.main:app
analysis:
  include: ["app/**/*.py"]
  exclude: [".venv/**", ".stateguard/**"]
runtime:
  mode: managed
  working_directory: .
  env_from_host:
    # The name on the left is what the test process sees.
    # The name on the right is a variable you set in your shell.
    STATEGUARD_TEST_WEBHOOK_SECRET: MY_TEST_WEBHOOK_SECRET
    RAZORPAY_WEBHOOK_SECRET: MY_TEST_WEBHOOK_SECRET
```

Use made-up test secrets, never live ones. The file holds only variable names, not the secrets themselves. In this example your app reads `RAZORPAY_WEBHOOK_SECRET`; change that to the name yours uses. The [ticket shop's file](examples/ticketing_merchant/stateguard.yaml) also shows the settings for the browser callback.

**2. Point to the function that delivers the order.** This is the one that issues the ticket, unlocks the course or ships the box:

```bash
uv run stateguard semantics confirm /path/to/repo --symbol app.domain.mint_admission_pass
```

**3. Say how your business works.** StateGuard won't guess whether you deliver before a payment is captured, how you recover from a crash, or how many servers you run:

```bash
uv run stateguard policy confirm /path/to/repo --fulfilment CAPTURE_REQUIRED --crash-recovery WEBHOOK_REDELIVERY --worker-deployment MULTIPLE_WORKERS
```

**4. Run it.** `verify` runs the standard checks:

```bash
uv run stateguard verify /path/to/repo
```

`explore` searches for a combination that breaks your app:

```bash
uv run stateguard explore /path/to/repo --depth 4
```

If you'd rather click than type, `uv run stateguard serve /path/to/repo` starts the dashboard for the same project.

<details>
<summary>Is your delivery function safe to call twice?</summary>

Some functions ignore repeats, so being called twice does no harm. If yours does, give StateGuard a function that takes a payment ID and returns how many times that order was delivered. It will judge by that count instead of the number of calls.

```bash
uv run stateguard semantics probe /path/to/repo --symbol app.domain.admission_passes_for
```

</details>

## What it checks

| Check | The question it answers |
|---|---|
| SG-01 Normal payment | Does an ordinary payment deliver exactly once? |
| SG-02 Duplicate webhook | Does the same webhook twice still deliver once? |
| SG-03 Retried webhook | If Razorpay thinks your reply failed and tries again, do you deliver again? |
| SG-04 Late, older event | Can an old "authorized" event undo or repeat a paid order? |
| SG-05 Forged webhook | Is a webhook with a bad signature ignored? |
| SG-06 Tampered callback | Is a browser callback with the wrong order or signature rejected? |
| SG-07 Closed browser | If the customer never comes back, does the webhook deliver on its own? |
| SG-08 Late authorisation | Do late payments follow the policy you chose? |
| SG-09 Webhook and browser | When both arrive, in either order, do you deliver once? |
| SG-10 Crash mid-order | After a crash, does the next webhook still deliver? |
| SG-11 Two servers at once | If a duplicate lands on another server mid-order, do you still deliver once? |

SG-10 and SG-11 wait until you've confirmed how you recover from crashes and that you run several workers.

`explore` goes further. It combines these events into sequences of up to six deliveries and tries them shortest first.

## Add it to your pull requests

```bash
uv run stateguard ci init /path/to/repo
```

This writes a GitHub Actions workflow that tests each pull request and adds the result to its summary. If you'd rather add the step yourself:

```yaml
- uses: Driv1216/StateGuard@v0.1.0
  with:
    project: .
    requirements: requirements.txt
    explore-depth: "3"
```

<details>
<summary>Exit codes, for other CI systems</summary>

| Exit code | `verify --ci` | `explore --ci` |
|---:|---|---|
| 0 | Every required check passed | No failure in any sequence tried |
| 1 | A proven failure | A failing sequence was found |
| 2 | Something required was not proven | The search did not finish |
| 3 | Usage or tool error | Usage or tool error |

</details>

## Can you trust the answer?

**A pass or a fail always comes from watching your app run.** If StateGuard couldn't test something, it says `UNVERIFIED`. If it needs a decision from you, it says `NEEDS INPUT`. Neither is ever counted as a pass.

**AI never decides the result.** If you connect a model, it can suggest which function delivers the order, explain a failure or draft a patch. You confirm the function, and a patch counts only once a fresh run passes. We tried letting AI pick the function by itself, and [it wasn't reliable enough](spike-test).

**We measured it, and it isn't perfect.** We wrote small payment apps, some with a planted bug and some correct, and tested StateGuard on ones it had never seen:

| Test | Bugs found | Correct apps wrongly blamed |
|---|---|---|
| First version | 1 of 17 | 0 of 8 |
| After the first round of fixes, on new apps | 2 of 6 | 0 of 3 |
| **Current engine, on new apps** | **5 of 8** | **0 of 4** |

So when StateGuard reports a failure, take it seriously. When it finds nothing, you've ruled out the sequences it tried, not every possible bug. The current result is short of the 90% target we set beforehand, and the misses were in code it couldn't follow. These apps are also small and written by us, so results on real code will differ. [Every run and every miss is published](benchmarks/reliability/README.md#every-run-so-far).

## What it can't do yet

- It supports Python 3.11 and FastAPI 0.141 only.
- It can't follow every coding style. Two known gaps are event handlers looked up in a dictionary and callback checks inside a FastAPI dependency.
- It crashes your app as the delivery function starts, not at every line inside it.
- It doesn't simulate restarts, clock changes or overlapping requests inside a single async process.
- It isn't a sandbox. It runs your code on your machine, so point it at a test database, never production.

## How it works

```mermaid
flowchart LR
    A[Your code] --> B[Map the<br/>payment flow]
    B --> C[You confirm what<br/>counts as delivery]
    C --> D[Run your app<br/>and break things]
    D --> E[Shortest failure<br/>and replay]
```

StateGuard first reads your code to find the webhook, the browser callback, the signature checks and the path to the delivery function. It then starts your app in fresh local processes, sends signed test requests, and traces when the delivery function starts and finishes. That's how it can stop or hold the app at the exact moment that matters.

The engine is Python. The dashboard is React and TypeScript and comes with the package. Progress streams live and picks up again after a dropped connection. Results are saved as JSON in your project's `.stateguard/` folder.

Want more detail? Read about the [product decisions](docs/STATEGUARD_CONTEXT.md), [how your app is run and traced](docs/RUNTIME_CAPABILITY.md), and [what's built so far](docs/CURRENT_STATE.md).

<details>
<summary>Connect an AI model (optional)</summary>

Add this to `stateguard.yaml`. The key itself stays in your environment.

```yaml
ai:
  provider: gemini
  model: your-structured-output-model
  api_key_env: GEMINI_API_KEY
```

For any other compatible Chat Completions service, use `provider: openai-compatible` with an HTTPS `base_url`.

</details>

<details>
<summary>Check against a real Razorpay Test Mode payment (optional)</summary>

If you already have a captured Test Mode payment with a paid order, StateGuard can compare it with the normal payment check, SG-01:

```bash
uv run stateguard verify /path/to/repo \
  --razorpay-test-payment-id-env RAZORPAY_PAYMENT_ID \
  --razorpay-test-key-id-env RAZORPAY_KEY_ID \
  --razorpay-test-key-secret-env RAZORPAY_KEY_SECRET
```

Pass the names of environment variables, not the values. StateGuard refuses live keys, only reads from Razorpay, and saves fingerprints rather than payment details.

A match raises that check's evidence level from E3 (seen running) to E4 (also matches a real test payment). It doesn't show that Razorpay sent the webhook or retried it, and it never turns a failed check into a pass.

</details>

## Contributing

Run the Python checks:

```bash
uv sync --all-groups --all-extras && uv run pytest && uv run ruff check src tests benchmarks scripts && uv run mypy
```

And the dashboard checks:

```bash
cd dashboard && npm ci && npm test && npm run build && npx playwright install chromium && npm run e2e
```

`uv run python scripts/record_demo.py` records the read-only demo again, and `npm run build:recorded` builds it.

## License

[MIT](LICENSE)
