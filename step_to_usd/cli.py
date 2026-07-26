"""End-to-end: STEP file -> sim-ready USD asset + scene -> validation report."""

from __future__ import annotations

import argparse
import os
import sys

from . import cad, usd, validate


def convert(
    step_path: str,
    out_dir: str,
    name: str = "Part",
    linear_deflection: float = 0.1,
    angular_deflection: float = 0.5,
    density: float = usd.STEEL_DENSITY,
    instances: int = 1,
    drop_height: float = 0.25,
    quiet: bool = False,
) -> dict:
    def say(*a):
        if not quiet:
            print(*a)

    os.makedirs(out_dir, exist_ok=True)

    say(f"[1/4] reading {step_path}")
    shape = cad.read_step(step_path)
    topo = cad.inspect(shape)
    say(f"      B-rep topology: {topo.summary()}")

    props = cad.mass_properties(shape)
    mass_kg = props["volume_m3"] * density
    say(f"      exact volume: {props['volume_m3'] * 1e6:.2f} cm^3"
        f"  surface: {props['area_m2'] * 1e4:.1f} cm^2")
    say(f"      mass @ {density:.0f} kg/m^3: {mass_kg:.4f} kg")

    say(f"[2/4] tessellating (linear deflection {linear_deflection} mm)")
    mesh = cad.tessellate(
        shape,
        linear_deflection=linear_deflection,
        angular_deflection=angular_deflection,
    )
    say(f"      {len(mesh.points):,} points  {len(mesh.triangles):,} triangles"
        f"  degenerate: {mesh.degenerate_triangles()}")
    bmin, bmax = mesh.bbox
    say(f"      size: {bmax[0] - bmin[0]:.3f} x {bmax[1] - bmin[1]:.3f}"
        f" x {bmax[2] - bmin[2]:.3f} m")

    asset_path = os.path.join(out_dir, f"{name.lower()}_asset.usda")
    scene_path = os.path.join(out_dir, f"{name.lower()}_scene.usda")

    say(f"[3/4] authoring USD")
    usd.author_asset(asset_path, mesh, name=name)
    say(f"      asset: {asset_path}")

    placements = [
        (0.18 * (i % 3), 0.18 * (i // 3), drop_height + 0.12 * i) for i in range(instances)
    ]
    usd.author_scene(
        scene_path,
        asset_path,
        mass_kg=mass_kg,
        center_of_mass=props["center_of_mass_m"],
        name=name,
        placements=placements,
    )
    say(f"      scene: {scene_path}  ({instances} instance(s))")

    say(f"[4/4] validating authored files from disk")
    checks = validate.validate_scene(scene_path, expect_instances=instances)
    ok = validate.report(checks) if not quiet else all(c.passed for c in checks)

    return {
        "asset": asset_path,
        "scene": scene_path,
        "topology": topo,
        "mass_kg": mass_kg,
        "points": len(mesh.points),
        "triangles": len(mesh.triangles),
        "checks_passed": sum(1 for c in checks if c.passed),
        "checks_total": len(checks),
        "ok": ok,
    }


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="step-to-usd",
        description="Convert a STEP (CAD B-rep) file into a simulation-ready OpenUSD asset + scene.",
    )
    p.add_argument("step", help="input .step / .stp file")
    p.add_argument("-o", "--out-dir", default="output", help="output directory")
    p.add_argument("-n", "--name", default="Part", help="prim / file base name")
    p.add_argument("--deflection", type=float, default=0.1,
                   help="linear deflection in STEP units (mm); lower = finer mesh")
    p.add_argument("--angular", type=float, default=0.5, help="angular deflection (rad)")
    p.add_argument("--density", type=float, default=usd.STEEL_DENSITY,
                   help="kg/m^3, used with the exact B-rep volume to set mass")
    p.add_argument("--instances", type=int, default=1,
                   help="how many instanceable copies to place in the scene")
    args = p.parse_args(argv)

    result = convert(
        args.step,
        args.out_dir,
        name=args.name,
        linear_deflection=args.deflection,
        angular_deflection=args.angular,
        density=args.density,
        instances=args.instances,
    )
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
