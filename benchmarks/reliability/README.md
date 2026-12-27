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
