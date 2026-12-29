"""Score the diagnostic rules on both labeled sets. python -m lab.evaluate"""
import json
import pathlib

from .diagnose import diagnose


def main():
    cases = json.loads((pathlib.Path(__file__).parents[1] / "tests" / "diagnosis_cases.json").read_text())
    for name in ("rule_cases", "held_out"):
        got = [(c, diagnose(c["log"])["category"]) for c in cases[name]]
        right = sum(c["label"] == g for c, g in got)
        wrong = sum(c["label"] != g and g != "unknown" for c, g in got)
        print(f"{name}: {right}/{len(got)} correct, {wrong} confidently wrong, "
              f"{len(got) - right - wrong} left as unknown")


if __name__ == "__main__":
    main()
