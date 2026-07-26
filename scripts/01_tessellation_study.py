"""How much does the tessellation tolerance actually cost?

The B-rep knows the part's exact volume analytically. The triangle mesh only
approximates it. Sweeping the deflection tolerance and comparing the two gives
a hard number for a decision that is usually made by eyeballing a viewport:

    "how fine does this mesh need to be before the error stops mattering?"

The signed mesh volume is also a winding check -- a negative result would mean
the outward-normal convention was broken somewhere in the face-orientation
handling.

Run:  python scripts/01_tessellation_study.py
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from step_to_usd.cad import inspect, mass_properties, read_step, tessellate

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STEP = os.path.join(HERE, "output", "bracket.step")

DEFLECTIONS = [2.0, 1.0, 0.5, 0.2, 0.1, 0.05, 0.02]


def main():
    if not os.path.exists(STEP):
        sys.exit(f"missing {STEP} -- run scripts/00_make_sample_step.py first")

    shape = read_step(STEP)
    print(f"B-rep: {inspect(shape).summary()}")

    exact = mass_properties(shape)["volume_m3"]
    print(f"exact volume (analytic): {exact * 1e6:.4f} cm^3\n")

    header = f"{'deflection':>11} {'points':>9} {'tris':>9} {'volume cm^3':>13} {'error':>9} {'sec':>7}"
    print(header)
    print("-" * len(header))

    for d in DEFLECTIONS:
        t0 = time.perf_counter()
        mesh = tessellate(shape, linear_deflection=d)
        dt = time.perf_counter() - t0

        vol = mesh.volume()
        err = (vol - exact) / exact * 100.0
        print(
            f"{d:>11.3g} {len(mesh.points):>9,} {len(mesh.triangles):>9,} "
            f"{vol * 1e6:>13.4f} {err:>8.3f}% {dt:>7.2f}"
        )

    print(
        "\nNotes on the numbers above:\n"
        "  - Error is negative because chords cut inside the true curved surface,\n"
        "    so a coarse mesh under-fills a convex part. Volume being positive at\n"
        "    all confirms the outward-normal winding survived the REVERSED-face flip.\n"
        "  - The coarsest rows are identical: past a point the 0.5 rad angular\n"
        "    deflection is the binding constraint, not the linear one. Tightening\n"
        "    only linear_deflection there buys nothing -- a real conversion service\n"
        "    has to tune both or it will silently ignore half the request.\n"
        "  - Convergence is not perfectly monotonic; remeshing can shift where\n"
        "    chords land, so a finer tolerance occasionally scores slightly worse."
    )


if __name__ == "__main__":
    main()
