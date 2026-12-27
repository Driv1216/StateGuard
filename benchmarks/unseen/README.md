# Unseen merchants

Nine merchants written after the first benchmark run led to engine fixes. Their labels were proven by the same oracle and committed before StateGuard was run on them.

- First run: 2 of 6 bugs, no false positives. See `history/01-795f55e.md`.
- After that run the engine was fixed using these merchants, so later scores are not a fair test.

The full list of runs is in [`../reliability/README.md`](../reliability/README.md).

```bash
uv run python benchmarks/unseen/run.py prove
```

```bash
uv run python benchmarks/unseen/run.py --commit "$(git rev-parse --short HEAD)"
```
