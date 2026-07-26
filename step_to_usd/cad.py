"""STEP in, triangles out -- the CAD half of the pipeline.

A STEP file carries B-rep (boundary representation) geometry: faces are exact
analytic or NURBS surfaces, not triangles. Simulators want triangles. So the
conversion is a real lossy step with a quality knob (deflection), not a
format rename -- which is why it gets its own module.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Tool
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_ReturnStatus
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_Orientation, TopAbs_ShapeEnum
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Shape

# STEP files from mechanical CAD are almost always in millimetres; USD physics
# wants metres. Getting this wrong is the classic "my part is 1000x too big"
# bug, so the factor is explicit everywhere rather than hidden in a constant.
MM_TO_M = 0.001


@dataclass
class Topology:
    """B-rep entity counts -- what a mesh format cannot tell you."""

    solids: int
    shells: int
    faces: int
    edges: int
    vertices: int

    def summary(self) -> str:
        return (
            f"solids={self.solids} shells={self.shells} faces={self.faces} "
            f"edges={self.edges} vertices={self.vertices}"
        )


@dataclass
class Mesh:
    """A triangulated shape, already scaled to metres.

    points are flat (x, y, z) triples; triangles index into points.
    """

    points: list[tuple[float, float, float]] = field(default_factory=list)
    triangles: list[tuple[int, int, int]] = field(default_factory=list)

    @property
    def bbox(self) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        zs = [p[2] for p in self.points]
        return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))

    def triangle_normals(self) -> list[tuple[float, float, float]]:
        """Geometric normal per triangle, from the winding order."""
        out = []
        for a, b, c in self.triangles:
            pa, pb, pc = self.points[a], self.points[b], self.points[c]
            u = (pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2])
            v = (pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2])
            n = (
                u[1] * v[2] - u[2] * v[1],
                u[2] * v[0] - u[0] * v[2],
                u[0] * v[1] - u[1] * v[0],
            )
            length = math.sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2)
            out.append((0.0, 0.0, 1.0) if length == 0 else (n[0] / length, n[1] / length, n[2] / length))
        return out

    def degenerate_triangles(self) -> int:
        """Triangles that reuse a vertex -- tessellation noise worth reporting."""
        return sum(1 for a, b, c in self.triangles if a == b or b == c or a == c)

    def volume(self) -> float:
        """Signed volume of the closed mesh, by the divergence theorem.

        Doubles as a correctness check on winding: if the REVERSED-face flip
        were wrong the normals would point inward and this would come out
        negative. Compared against the exact B-rep volume it also quantifies
        exactly how much the tessellation tolerance cost.
        """
        total = 0.0
        for ia, ib, ic in self.triangles:
            a, b, c = self.points[ia], self.points[ib], self.points[ic]
            cross = (
                b[1] * c[2] - b[2] * c[1],
                b[2] * c[0] - b[0] * c[2],
                b[0] * c[1] - b[1] * c[0],
            )
            total += a[0] * cross[0] + a[1] * cross[1] + a[2] * cross[2]
        return total / 6.0


def read_step(path: str) -> TopoDS_Shape:
    """Load a STEP file into a single OCCT shape."""
    reader = STEPControl_Reader()
    status = reader.ReadFile(str(path))
    if status != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise RuntimeError(f"STEP read failed ({status}): {path}")
    reader.TransferRoots()
    shape = reader.OneShape()
    if shape.IsNull():
        raise RuntimeError(f"STEP contained no transferable shape: {path}")
    return shape


def inspect(shape: TopoDS_Shape) -> Topology:
    """Count B-rep entities by walking the topology tree."""
    kinds = {
        "solids": TopAbs_ShapeEnum.TopAbs_SOLID,
        "shells": TopAbs_ShapeEnum.TopAbs_SHELL,
        "faces": TopAbs_ShapeEnum.TopAbs_FACE,
        "edges": TopAbs_ShapeEnum.TopAbs_EDGE,
        "vertices": TopAbs_ShapeEnum.TopAbs_VERTEX,
    }
    counts = {}
    for name, enum in kinds.items():
        exp = TopExp_Explorer(shape, enum)
        n = 0
        while exp.More():
            n += 1
            exp.Next()
        counts[name] = n
    return Topology(**counts)


def mass_properties(shape: TopoDS_Shape, scale: float = MM_TO_M) -> dict[str, float]:
    """Exact volume and surface area from the B-rep, before any tessellation.

    Worth doing here rather than on the mesh: these come off the analytic
    surfaces, so they are the ground truth a tessellated approximation is
    later judged against.
    """
    vprops = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, vprops)
    sprops = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, sprops)

    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    xmin, ymin, zmin, xmax, ymax, zmax = box.Get()

    com = vprops.CentreOfMass()

    return {
        # length^3 and length^2 scale by the cube and square of the factor
        "volume_m3": vprops.Mass() * scale**3,
        "area_m2": sprops.Mass() * scale**2,
        "center_of_mass_m": (com.X() * scale, com.Y() * scale, com.Z() * scale),
        "bbox_min": (xmin * scale, ymin * scale, zmin * scale),
        "bbox_max": (xmax * scale, ymax * scale, zmax * scale),
    }


def tessellate(
    shape: TopoDS_Shape,
    linear_deflection: float = 0.1,
    angular_deflection: float = 0.5,
    scale: float = MM_TO_M,
) -> Mesh:
    """B-rep -> triangle mesh.

    linear_deflection is in the STEP's own units (mm): the maximum distance the
    triangles may stray from the true surface. Lower means more triangles.
    """
    # Mutates the shape in place, attaching a Poly_Triangulation to each face.
    BRepMesh_IncrementalMesh(shape, linear_deflection, False, angular_deflection, True)

    mesh = Mesh()
    exp = TopExp_Explorer(shape, TopAbs_ShapeEnum.TopAbs_FACE)
    while exp.More():
        face = TopoDS.Face_s(exp.Current())
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is None:
            exp.Next()
            continue

        transform = loc.Transformation()
        offset = len(mesh.points)

        for i in range(1, tri.NbNodes() + 1):  # OCCT indices are 1-based
            p = tri.Node(i).Transformed(transform)
            mesh.points.append((p.X() * scale, p.Y() * scale, p.Z() * scale))

        # A face tagged REVERSED describes the same surface with the opposite
        # outward direction, so its winding must be flipped to keep every
        # normal pointing out of the solid.
        reversed_face = face.Orientation() == TopAbs_Orientation.TopAbs_REVERSED
        for i in range(1, tri.NbTriangles() + 1):
            a, b, c = tri.Triangle(i).Get()
            if reversed_face:
                a, c = c, a
            mesh.triangles.append((a - 1 + offset, b - 1 + offset, c - 1 + offset))

        exp.Next()

    if not mesh.triangles:
        raise RuntimeError("tessellation produced no triangles")
    return mesh
