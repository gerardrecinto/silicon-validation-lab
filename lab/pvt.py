"""Synthetic process-voltage-temperature model and the statistics run on its output.

Nothing here is measured silicon. The equations are made up to give stable,
believable shapes: slow corners, low voltage and heat reduce timing margin.
"""
import math
import random
import statistics

CORNERS = {"SS": 0.90, "TT": 1.00, "FF": 1.10}
VOLTAGES = (0.70, 0.75, 0.80)
TEMPS = (-20.0, 25.0, 105.0)
TARGET_MHZ = 1000.0


def matrix(corners=tuple(CORNERS), voltages=VOLTAGES, temps=TEMPS):
    return [(c, v, t) for c in corners for v in voltages for t in temps]


def measure(corner, voltage, temp_c, slowdown=0.0, seed=0, samples=30):
    """Return synthetic samples for one PVT point. Same inputs, same output."""
    rng = random.Random(f"{corner}/{voltage}/{temp_c}/{seed}")
    fmax = 1350.0 * CORNERS[corner] * (1 + 1.2 * (voltage - 0.75)) * (1 - 0.0008 * (temp_c - 25))
    fmax *= 1 - slowdown
    latency = 2.0e3 / fmax
    power = 1.8 * (voltage / 0.75) ** 2 * (1 + 0.004 * (temp_c - 25)) * CORNERS[corner]
    margin = (fmax - TARGET_MHZ) / TARGET_MHZ
    error_rate = 0.0 if margin > 0.02 else min(1.0, (0.02 - margin) * 2)
    return {
        "synthetic": True,
        "fmax_mhz": [round(rng.gauss(fmax, fmax * 0.006), 2) for _ in range(samples)],
        "latency_us": [round(rng.gauss(latency, latency * 0.01), 4) for _ in range(samples)],
        "power_w": [round(rng.gauss(power, power * 0.01), 4) for _ in range(samples)],
        "timing_margin": round(margin, 4),
        "error_rate": round(error_rate, 4),
    }


def percentile(values, p):
    s = sorted(values)
    k = (len(s) - 1) * p / 100
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def summary(values):
    mean = statistics.fmean(values)
    sd = statistics.stdev(values) if len(values) > 1 else 0.0
    # normal approximation, fine for n >= 30
    half = 1.96 * sd / math.sqrt(len(values))
    return {"n": len(values), "mean": mean, "stdev": sd, "p50": percentile(values, 50),
            "p95": percentile(values, 95), "ci95": [mean - half, mean + half]}


def outliers(values, limit=3.5):
    """Indexes whose modified z-score (median and MAD) is past the limit."""
    med = statistics.median(values)
    mad = statistics.median(abs(v - med) for v in values)
    if mad == 0:
        return [i for i, v in enumerate(values) if v != med]
    return [i for i, v in enumerate(values) if abs(0.6745 * (v - med) / mad) > limit]


def regressed(base, new, threshold=0.03, higher_is_better=False):
    """True when the mean moved the wrong way past the threshold AND the CIs do not overlap."""
    a, b = summary(base), summary(new)
    change = (b["mean"] - a["mean"]) / a["mean"]
    if higher_is_better:
        return change < -threshold and b["ci95"][1] < a["ci95"][0]
    return change > threshold and b["ci95"][0] > a["ci95"][1]
