# Lab readiness and safety

Written practice for a simulated bench. It does not replace site ESD training, the equipment manual or a lab owner's approval.

## Before a run

1. Wrist strap on and tested, mat grounded, board in an ESD bag until it is on the mat
2. Supply output off, current limit set, voltage checked against the board rating
3. Chamber interlock closed and reading closed, nothing left inside from the last run
4. Serial console connected and showing output
5. Device reserved in the queue so nobody else drives it

## When something is wrong

```mermaid
flowchart TD
  f[run failed] --> s{smoke, heat, smell?}
  s -->|yes| e[stop, cut power with the lab's emergency procedure, call the lab owner]
  s -->|no| q{same build fails on a second device?}
  q -->|yes| fw[suspect firmware: reproduce on QEMU, bisect from known-good]
  q -->|no| b{another build passes on this device?}
  b -->|yes| fw
  b -->|no| h[suspect the bench: quarantine, check cables, power, console, host]
```

Never defeat an interlock to get a run through. Never retry a thermal or power fault automatically.
