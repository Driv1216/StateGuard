# Reliability benchmark

How many payment bugs does StateGuard find, and does it ever blame a correct merchant?

The benchmark has 25 small FastAPI merchants: 17 with one seeded bug each and 8 that are correct. They cover six designs, including manual and SDK signature checks, sync and async handlers, nested routers, an order state machine, a value function that ignores repeats, and webhook-only payments.

Each folder in `merchants/<family>/` holds one bug. It contains only the files that differ from that family's `base/`.

## Why the labels can be trusted

`oracle.py` proves every label without using StateGuard. It signs its own requests and runs, kills and overlaps its own processes.

- Each seeded bug must show itself, and must stay hidden in every shorter history.
- Each correct merchant must deliver exactly once through up to 14 histories, and never for a forged, tampered or merely authorized payment.

The labels, the scorer and the pass gates were committed before StateGuard was first run on these merchants. The fingerprint in `RESULTS.md` covers all of them.

## What counts

- **Found:** at least one `VERIFIED FAIL` or counterexample on a merchant with a bug.
- **False positive:** the same on a correct merchant.
- **Out of scope:** three bugs need something StateGuard does not simulate: a clean restart, the clock moving, or a crash inside the value function. They stay in the total so the headline number includes them.

## Every run so far

These 25 merchants have been scored more than once, and the engine was fixed after the first run. Only a first run is a fair test, so all of them are kept in `history/`.

| Run | Merchants | Bugs found | False positives | Fair test? |
|---|---|---|---|---|
| [1](history/01-3cf6cda.md) | these 25 | 1 of 17 | 0 of 8 | Yes, first run |
| [2](history/02-795f55e.md) | these 25 | 13 of 17 | 0 of 8 | No, the engine was fixed using them |
| [3](../unseen/history/01-795f55e.md) | [9 unseen](../unseen) | 2 of 6 | 0 of 3 | Yes, first run |
| [4](../unseen/history/02-4f80874.md) | the same 9 | 6 of 6 | 0 of 3 | No, the engine was fixed using them |
| [5](../unseen_final/history/01-4f80874.md) | [12 final unseen](../unseen_final) | **5 of 8** | **0 of 4** | **Yes, first run and the last fix came before it** |

Run 5 is the number to quote. It missed the 90% detection gate that was set before the first run. The three misses:

- `music_no_claim` and `music_cache` pick the event handler from a dictionary, which the source analysis cannot follow. Every check there is `UNVERIFIED` and the explorer refuses to start.
- `gym_separate_keys` checks its callback signature inside a FastAPI dependency, so SG-09 is `UNVERIFIED` and the explorer left the callback out. It then reported no failure in the sequences it could try, and wrongly gave the reason as "no checkout callback". That reason was corrected afterwards. Nothing about detection was changed.

In the first run StateGuard could not read calls between functions in the same file, routers added with `include_router`, or signatures checked by hand in ordinary ways.

## Limits

These merchants were written for this benchmark by the same project that is being tested. They are small and are not a sample of real merchants, so the detection rate does not predict the rate on real code. The Razorpay SDK is replaced by its two signature checks.

## Run it

```bash
uv run python benchmarks/reliability/oracle.py
```

```bash
uv run python benchmarks/reliability/score.py --commit "$(git rev-parse --short HEAD)"
```

This benchmark is separate from the frozen experiment in `spike-test/`, which keeps its original `NO_GO` result.
