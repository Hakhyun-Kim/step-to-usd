"""The whole pipeline in one go, then validation of what landed on disk.

Same thing the CLI does; kept as a script so the stages are readable in order
next to the study in 01.

Run:  python scripts/02_convert_and_validate.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from step_to_usd.cli import convert

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STEP = os.path.join(HERE, "output", "bracket.step")
OUT = os.path.join(HERE, "output")


def main():
    if not os.path.exists(STEP):
        sys.exit(f"missing {STEP} -- run scripts/00_make_sample_step.py first")

    result = convert(STEP, OUT, name="Bracket", linear_deflection=0.1, instances=3)

    print()
    if result["ok"]:
        print(f"OK: {result['checks_passed']}/{result['checks_total']} checks passed")
        print(f"    {result['scene']}")
    else:
        print(f"FAILED: {result['checks_passed']}/{result['checks_total']} checks passed")

    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
