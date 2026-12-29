# Design

## Requirements

Queue a PVT matrix per firmware build, give each run to exactly one compatible device, survive a dead agent, accept each result once, and never promote a build that failed or got slower.

## Parts

```mermaid
flowchart LR
  ui[React dashboard] --> api[Flask API] --> db[(PostgreSQL)]
  agent[agent on lab host] -->|claim, heartbeat, signed result| api
  agent --> bench[SCPI bench simulator]
  agent --> qemu[QEMU Cortex-M3 + firmware]
```

```mermaid
sequenceDiagram
  participant A as agent
  participant S as API
  A->>S: claim(device)
  S-->>A: run + lease token (30s)
  loop every 5s
    A->>S: heartbeat
  end
  A->>S: result + HMAC
  S-->>A: passed or failed
```

## Decisions

| chose | over | why | costs | flip when |
|---|---|---|---|---|
| PostgreSQL as the queue | Kafka or RabbitMQ | claim, lease and result change in one transaction | polling, one database to scale | thousands of agents |
| agents pull | server pushes | lab hosts need no inbound port | up to 2s start delay | sub-second dispatch matters |
| HTTP polling in the UI | WebSocket | 3s refresh is enough here | wasted requests | live telemetry streams |
| JSONB for measurements | a NoSQL store | shape varies, volume is small | not built for high-volume parametrics | raw samples reach millions of rows: move them to object storage or a column store |
| rules for triage | a model | every answer cites a line, same answer twice | misses new failure text | a labeled set of real failures exists |

## State

Runs: see the README diagram. Devices: `available` to `busy` on claim, back on result, `quarantined` after 3 equipment or communication failures in a row, released only with a name and a reason.

## Threats

| threat | handled by | left open |
|---|---|---|
| stale agent writes after losing a run | lease token checked in the same transaction | - |
| result altered in transit | HMAC over the exact bytes | anyone with the token can sign |
| wrong firmware tested | agent reports the built SHA, server compares | the agent is trusted to tell the truth |
| software drives real equipment | client refuses non-loopback unless `LAB_ALLOW_HARDWARE=1`, voltage and temperature limits | limits are examples, not a device rating |

## Backlog

1. Per-agent keys instead of one token
2. Handler and changeover-kit simulator
3. PyVISA adapter behind the same client interface
4. JUnit export for build-board
