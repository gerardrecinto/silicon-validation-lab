"""Rule-based failure triage. Every answer cites the log lines it came from.

It suggests. It never changes a result and never touches equipment.
"""
import re

RULES = [
    ("firmware", r"HardFault|HWTEST: \d+/\d+ passed.*FAIL|\[FAIL\]|watchdog reset|boot failed|stack overflow"),
    ("communication", r"UART (timeout|framing)|CRC mismatch|device not responding|SCPI timeout"),
    ("equipment", r"interlock open|chamber not ready|handler (fault|jam)|instrument offline"),
    ("electrical_thermal", r"over-?temperature|thermal alarm|over-?current|supply droop|timing margin below"),
    ("network", r"Name or service not known|Temporary failure in name resolution|Connection (refused|reset)|unreachable"),
    ("database", r"psycopg|could not connect to server|deadlock detected|too many connections"),
    ("os", r"Out of memory|No space left on device|Permission denied|Killed process"),
    ("runner", r"agent lost|heartbeat missed|lease expired|timeout after \d+"),
    ("infrastructure", r"docker daemon|artifact not found|toolchain missing|No such file or directory"),
]
ACTIONS = {
    "firmware": "Reproduce on QEMU with the same build SHA, then bisect from the last known-good build.",
    "communication": "Check cabling and baud settings, rerun on a second device.",
    "equipment": "Hold the device. A person checks the equipment before any retry.",
    "electrical_thermal": "Compare with the same build at nominal V and T before blaming firmware.",
    "network": "Resolve and ping the endpoint from the agent host.",
    "database": "Check database health and connection count.",
    "os": "Check disk, memory and permissions on the agent host.",
    "runner": "Check the agent process and host, then requeue.",
    "infrastructure": "Verify the artifact path and toolchain version.",
    "unknown": "Not enough evidence. Collect the full log and escalate.",
}


def diagnose(log):
    hits = {}
    for n, line in enumerate(log.splitlines(), 1):
        for category, pattern in RULES:
            if re.search(pattern, line, re.I):
                hits.setdefault(category, []).append({"line": n, "text": line.strip()[:200]})
    if not hits:
        category, confidence, evidence = "unknown", 0.0, []
    else:
        # RULES order breaks ties: earlier categories are more specific
        category = max(hits, key=lambda c: len(hits[c]))
        confidence = round(len(hits[category]) / sum(map(len, hits.values())), 2)
        evidence = hits[category][:5]
    return {"category": category, "confidence": confidence, "evidence": evidence,
            "suggested_action": ACTIONS[category], "needs_human_approval": True, "verified": False}
