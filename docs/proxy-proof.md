# Task Fabric: reproducible governed-inference proof

This local synthetic proof exercises the actual inference proxy with a mock
upstream. It is not a client deployment, a third-party certification, or
evidence of production adoption.

## Reproduce

On Linux with Git and Python 3.10+ (verified on Python 3.14.8):

```sh
git clone https://github.com/QuantumHeronLabs/task-fabric-svn.git
cd task-fabric-svn
python3 -I -B scripts/repro_proxy_proof.py --repo .
```

For an existing clone, run the final command from its root. No API key, model,
GPU, package installation, Rust compilation, running service, or paid inference
is required. The proof uses an ephemeral loopback HTTP mock and a temporary
Unix socket, and supplies exclusively synthetic credential values. It does not
contact the real router.

Expected output: six PASS lines, a `summary: 6/6 checks passed` line, and
exit status 0. Rejected requests do not reach the mock upstream; exactly
one allowed request reaches it. A failing check exits nonzero. The script
prints the checkout revision and Python version so results can be reproduced
against the same source.

| Demonstrated control | Observed behavior |
|---|---|
| Fail closed at startup | Missing proxy secret refused (exit 2). |
| Contract validation | Unix-socket contract matched the manifest. |
| Model pinning | Unauthorized model rejected (HTTP 400, zero upstream calls). |
| Identity and credential controls | Spoofed client identity stripped, canonical synthetic credential injected, HMAC verified. |
| Request size cap | Oversized request rejected (HTTP 413). |
| Request count cap | Further request refused (HTTP 429). |

The [original independent replay](proxy-proof-replay.txt) ran on a clean,
detached checkout of [proxy source revision `abb3355`](https://github.com/QuantumHeronLabs/task-fabric-svn/tree/abb3355f0444691bc67fe47643a652ab3c41002b)
on Dec 31, 2026. It passed all six checks in 1.129 seconds after checkout.
The integrated script preserves those six checks, with a relative entry point
and an isolated startup-check environment. Runtime depends on the machine and
checkout; the original receipt is historical, not a benchmark guarantee.

## Boundaries

Rejected attempts consume request slots. The proof establishes the listed
request-count/size, model, contract, and credential/identity controls in this
synthetic fixture. It does **not** establish per-task dollar budgets
(`max_cost_usd`), per-token billing, unknown-price rejection, hardened
hostile-code isolation, or external production adoption. Monetary enforcement
lives in the separate Governor service. The append-only task ledger was
inspected but is not exercised by this proof. It does not re-run or establish
the complete Rust/Python test suite.

See the [repository's honest limits](../README.md#honest-limits--roadmap)
and the [QHL engineering work page](https://quantumheronlabs.com/work/).
