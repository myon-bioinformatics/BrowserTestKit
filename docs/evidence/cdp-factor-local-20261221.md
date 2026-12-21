# CDP initialization sharing × repeated passive observation (2026-12-21 JST)

This is the local, opt-in four-condition experiment on the **existing real Chromium fixture**, not a CI-duration benchmark. It was acquired at [BTK d97460d](https://github.com/myon-bioinformatics/BrowserTestKit/commit/d97460d32869f630a8c548cda03b0a7ff4cf95e0) using [test_chrome_cdp_slices_with_real_chromium](https://github.com/myon-bioinformatics/BrowserTestKit/blob/d97460d32869f630a8c548cda03b0a7ff4cf95e0/tests/python/test_chrome_cli.py), [NagoyAction 3cd2ae1](https://github.com/myon-bioinformatics/NagoyAction/commit/3cd2ae1aa2ecf75cf384f27114cde5160e8cc5ae) and [yourself 291368d](https://github.com/myon-bioinformatics/yourself/commit/291368db2d4290ff2489bc58d5e36886db1db96e). All five local source Git blob hashes were rechecked against those commits. The raw [JSONL](cdp-factor-local-20261221.jsonl) has 22 records (context, 20 trials, summary), SHA-256 `3f6983d521bb0551e03a7d296987aa1bee903a8fcdb971caac1dd31746ac7387`; the source/input hashes and Chromium binary hash are in its context record.

## Conditions

Linux x86-64 local host, 9 usable CPUs, Python 3.12.16, Chromium 153.0.8010.0 headless shell, 390×844, budget 300 ms, same HTML and seven checks (console, net, security, layout, a11y, storage, eval), eval once last to retain isolation from its mutation. Five complete trials per condition, interleaved using seeded shuffled arm order per repetition. Each trial uses a fresh subprocess and temp site. Independent means seven `chrome_inspect` calls; shared means one call selecting all seven checks. For the repeated passive layout condition a test-only wrapper invokes the existing `_observe_layout` twice and checks stable layout fields, returning the first observation; the reuse condition invokes it once. No new production code or measurement engine. Launches and layout reads are counted by instrumenting the existing calls. This is not a measurement of concurrent workers.

## Results

Medians (n=5); wall range shown. CPU is waited-child core-seconds, RSS is the median of the sampled simultaneous root+descendant sum peak in each trial. J uses the existing NagoyAction CPU reference model (nominal ubuntu-26.04 label, not measured local electricity).

| CDP | passive layout | launches | layout reads | wall s (min–max) | CPU s | RSS MiB | estimated J |
|---|---|---:|---:|---:|---:|---:|---:|
| independent | repeated | 7 | 2 | 6.010 (5.681–6.722) | 6.940 | 369.70 | 29.56 |
| independent | reuse | 7 | 1 | 6.213 (6.029–6.293) | 6.733 | 368.81 | 28.68 |
| shared | repeated | 1 | 2 | 1.207 (1.017–1.292) | 1.009 | 371.86 | 4.30 |
| shared | reuse | 1 | 1 | 1.326 (1.199–1.494) | 1.279 | 371.39 | 5.45 |

All twenty actual trials passed the fixture assertions. Stable observations have the same SHA-256 `9dba1cd1021a815223dfa5938f584c8ac44d0371faed903881748c7cdf6df931` after normalizing the fixture port/executable path and sorting unordered console/network arrivals; storage names and cookie metadata (not secret values), accessibility, security, layout overflow and eval value agree. **Not full byte-for-byte equality**: the raw layout node count was 38 throughout, but JS heap ranged 512000–822980 bytes, and event arrival order is not asserted. Unnormalized dynamic observations must remain separate. This does not authorize eliminating checks whose contract depends on those measurements or on independent browser state.

The existing `yourself.process_rss_snapshot`, `process_usage(scope="waited_children")`, NagoyAction `localci_budget_probe.rss_total` and `ci_energy_estimate` were used. 3171 / 3193 snapshots were complete and usable; 22 partial snapshots excluded. Nominal sample sleep 20 ms; sampling misses transient peaks/processes, shared pages are double-counted, observer excluded. No true instantaneous peak or real power measurement.

## Decision

For this fixture, sharing startup removes six launches and lowers wall/CPU dramatically with approximately unchanged sampled tree RSS (slightly increased medians). Skipping the second layout read did **not** improve median wall in either mode, so no claim of additive speedup. Retain existing shared CDP path and existing semantic regression; do not change the independent execution guarantees or adopt further memoization from this result. The earlier five-trial 1.637/0.800/0.271/0.270 s reference is not a matched baseline for these local measurements (different recorded conditions). No extrapolation to other pages, workflow wall, runner billing, queue, or the fleet. No automatic repeat, new dependency, workflow, or performance gate.
