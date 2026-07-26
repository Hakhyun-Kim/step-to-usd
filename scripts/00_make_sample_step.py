"""Author a sample mechanical part and write it out as STEP.

The repo ships no binary CAD files: the test input is generated from code, so
the whole pipeline is reproducible from a clean checkout with zero external
assets. The part is deliberately not a box -- it mixes planar, cylindrical and
toroidal (fillet) faces, which is what makes tessellation quality a real
decision rather than a formality.

Run:  python scripts/00_make_sample_step.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.Interface import Interface_Static
from OCP.STEPControl import STEPControl_StepModelType, STEPControl_Writer
from OCP.TopAbs import TopAbs_ShapeEnum
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

from step_to_usd.cad import inspect

OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "output")

# All dimensions in millimetres, as a mechanical CAD file would be.
PLATE = (120.0, 80.0, 10.0)
HOLE_R = 6.0
HOLE_INSET = 15.0
BOSS_R = 18.0
BOSS_H = 22.0
BORE_R = 9.0
FILLET_R = 3.0


def build_bracket():
    """A plate with four corner bolt holes, a central boss, and a through bore."""
    dx, dy, dz = PLATE
    part = BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), dx, dy, dz).Shape()

    # central boss standing on the plate
    boss_axis = gp_Ax2(gp_Pnt(dx / 2, dy / 2, dz), gp_Dir(0, 0, 1))
    boss = BRepPrimAPI_MakeCylinder(boss_axis, BOSS_R, BOSS_H).Shape()
    part = BRepAlgoAPI_Fuse(part, boss).Shape()

    # fillet the ring where the boss meets the plate: this is where the
    # toroidal faces come from, and the first thing a coarse tessellation
    # visibly ruins.
    fillet = BRepFilletAPI_MakeFillet(part)
    added = 0
    exp = TopExp_Explorer(part, TopAbs_ShapeEnum.TopAbs_EDGE)
    while exp.More():
        edge = TopoDS.Edge_s(exp.Current())
        try:
            fillet.Add(FILLET_R, edge)
            added += 1
        except Exception:  # not every edge admits this radius
            pass
        exp.Next()
    if added:
        try:
            part = fillet.Shape()
        except Exception:
            print("  (fillet failed, continuing unfilleted)")

    # bore straight down through the boss and the plate
    bore_axis = gp_Ax2(gp_Pnt(dx / 2, dy / 2, -1.0), gp_Dir(0, 0, 1))
    bore = BRepPrimAPI_MakeCylinder(bore_axis, BORE_R, dz + BOSS_H + 2.0).Shape()
    part = BRepAlgoAPI_Cut(part, bore).Shape()

    # four corner bolt holes
    for cx in (HOLE_INSET, dx - HOLE_INSET):
        for cy in (HOLE_INSET, dy - HOLE_INSET):
            axis = gp_Ax2(gp_Pnt(cx, cy, -1.0), gp_Dir(0, 0, 1))
            hole = BRepPrimAPI_MakeCylinder(axis, HOLE_R, dz + 2.0).Shape()
            part = BRepAlgoAPI_Cut(part, hole).Shape()

    return part


def write_step(shape, path):
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    writer = STEPControl_Writer()
    writer.Transfer(shape, STEPControl_StepModelType.STEPControl_AsIs)
    status = writer.Write(path)
    print(f"  write status: {status}")


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(OUT_DIR, "bracket.step")

    print("building bracket (mm)...")
    part = build_bracket()
    print("  topology:", inspect(part).summary())

    print(f"writing {out}")
    write_step(part, out)
    size = os.path.getsize(out)
    print(f"done: {out} ({size:,} bytes)")


if __name__ == "__main__":
    main()
