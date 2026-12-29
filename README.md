# silicon-validation-lab

**[Live demo](https://gerardrecinto.github.io/silicon-validation-lab/demo/)** · [project page](https://gerardrecinto.github.io/silicon-validation-lab/)

[![ci](https://github.com/gerardrecinto/silicon-validation-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/gerardrecinto/silicon-validation-lab/actions/workflows/ci.yml)

Schedules firmware validation runs across a matrix of voltage, temperature and process corner, and rejects a build that is slower than the last known-good one.

![Dashboard: rejected build and PVT margin heatmap](docs/screenshot.png)

The devices, bench and measurements are simulated. The firmware boot is real: QEMU Cortex-M3 running [ai-accelerator-firmware-library](https://github.com/gerardrecinto/ai-accelerator-firmware-library) built from a pinned commit. No physical silicon, no lab hardware.

## Run it

Needs Docker, make and openssl. The first build downloads an ARM toolchain, so give it a few minutes.

```
git clone https://github.com/gerardrecinto/silicon-validation-lab && cd silicon-validation-lab
make demo
```

You should see one build promoted and one rejected, then a dashboard at http://127.0.0.1:8096. `make down` removes it all.

Port taken: change `WEB_PORT` in `.env`. Anything else: `docker compose logs api`.

## What happens

```mermaid
stateDiagram-v2
  [*] --> queued: schedule matrix
  queued --> running: device claims (lease)
  running --> queued: lease expires, retries left
  running --> error: lease expires, none left
  running --> passed: signed result
  running --> failed: signed result
  queued --> cancelled
  running --> cancelled
```

Once a batch finishes, the gate compares each point with the last known-good build. A failed point, or a mean that moved more than 3% the wrong way with non-overlapping 95% intervals, rejects the build.

| part | what it does |
|---|---|
| `lab/store.py` | PostgreSQL scheduler: `SKIP LOCKED` claims, leases, retries, quarantine, gate |
| `lab/api.py` | Flask REST API, CSV export, `/metrics`, JSON logs with a correlation id |
| `agent/agent.py` | standard-library Python agent for Linux or Windows hosts |
| `lab/pvt.py` | synthetic PVT model, percentiles, intervals, outliers, regression test |
| `lab/instruments.py` | SCPI-style power supply and chamber simulator with limits and interlock |
| `lab/diagnose.py` | rule-based triage that cites log lines, says unknown when it has nothing |
| `web/` | React and TypeScript dashboard |
| `Jenkinsfile`, `vars/` | declarative pipeline and one shared library step |

## Tests

`make test` runs the scheduler tests on a throwaway PostgreSQL, including eight devices racing for one run, a dead agent, a tampered result and a wrong firmware version. Web: `cd web && npm ci && npx jest && npx playwright test`.

## Diagnostics accuracy

`python -m lab.evaluate` on synthetic logs: 10/10 on cases written with the rules, 2/12 on cases written without looking at them, 0 confidently wrong. The other 10 come back as unknown. It is a first-pass filter, not a diagnosis.

## Limits

- QEMU proves the firmware logic boots and passes its tests. It says nothing about timing, power, analog behaviour or a real part. That is post-silicon work.
- The PVT equations are made up. FF, TT and SS are labels, not process data.
- One shared token for operators and agents. A result signature catches corruption and stale agents, not a holder of the token.
- No TLS, users or rate limit. It binds to 127.0.0.1.
- No handler or robot simulator, no PyVISA, JTAG, Splunk or Power BI connection. The CSV export is the hand-off point.

More: [design and trade-offs](docs/DESIGN.md) · [lab readiness and safety](docs/LAB.md)

MIT
