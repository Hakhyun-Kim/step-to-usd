"""Re-open the authored files and prove they carry the simulation semantics.

The point of the exercise is that the *file* is sim-ready, not the Python
session that produced it. So validation deliberately throws away everything
in memory, opens the scene layer from disk, and reaches the geometry the only
way a consumer would: through the reference, across the instance boundary.
"""

from __future__ import annotations

from dataclasses import dataclass

from pxr import Usd, UsdGeom, UsdPhysics, UsdShade


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""

    def line(self) -> str:
        return f"  [{'PASS' if self.passed else 'FAIL'}] {self.name}" + (
            f" -- {self.detail}" if self.detail else ""
        )


def validate_scene(scene_path: str, expect_instances: int = 1) -> list[Check]:
    checks: list[Check] = []

    def check(name, passed, detail=""):
        checks.append(Check(name, bool(passed), detail))
        return passed

    stage = Usd.Stage.Open(scene_path)
    if not check("scene layer opens", stage is not None, scene_path):
        return checks

    check("stage up-axis is Z", UsdGeom.GetStageUpAxis(stage) == UsdGeom.Tokens.z)
    mpu = UsdGeom.GetStageMetersPerUnit(stage)
    check("stage metersPerUnit is 1.0 (metres)", abs(mpu - 1.0) < 1e-9, f"{mpu}")
    check("scene has a defaultPrim", bool(stage.GetDefaultPrim()))

    # --- physics scene ---
    physics_scenes = [p for p in stage.Traverse() if UsdPhysics.Scene(p)]
    if check("UsdPhysics.Scene present", physics_scenes):
        ps = UsdPhysics.Scene(physics_scenes[0])
        g = ps.GetGravityMagnitudeAttr().Get()
        check("gravity magnitude authored", g is not None and g > 0, f"{g} m/s^2")

    # --- instancing ---
    instances = [p for p in stage.Traverse() if p.IsInstance()]
    check(
        f"{expect_instances} instanceable part reference(s)",
        len(instances) == expect_instances,
        f"found {len(instances)}",
    )
    prototypes = stage.GetPrototypes()
    check(
        "instances share exactly one prototype",
        len(prototypes) == 1,
        f"{len(prototypes)} prototype(s) for {len(instances)} instance(s)",
    )

    # --- per-instance rigid-body state ---
    if instances:
        rigid = [p for p in instances if p.HasAPI(UsdPhysics.RigidBodyAPI)]
        check("every instance has RigidBodyAPI", len(rigid) == len(instances),
              f"{len(rigid)}/{len(instances)}")

        massed = [p for p in instances if p.HasAPI(UsdPhysics.MassAPI)]
        check("every instance has MassAPI", len(massed) == len(instances),
              f"{len(massed)}/{len(instances)}")

        if massed:
            m = UsdPhysics.MassAPI(massed[0]).GetMassAttr().Get()
            check("mass is positive", m is not None and m > 0, f"{m:.4f} kg")

        check(
            "instance carries an external reference",
            instances[0].HasAuthoredReferences(),
        )

    # --- geometry, reached through the instance proxy ---
    meshes = [
        p
        for p in Usd.PrimRange.Stage(stage, Usd.TraverseInstanceProxies())
        if p.IsA(UsdGeom.Mesh)
    ]
    if check("mesh reachable through instance proxy", meshes, f"{len(meshes)} mesh(es)"):
        mesh = UsdGeom.Mesh(meshes[0])

        points = mesh.GetPointsAttr().Get()
        check("mesh has points", points is not None and len(points) > 0,
              f"{len(points) if points else 0} points")

        counts = mesh.GetFaceVertexCountsAttr().Get()
        check(
            "mesh is fully triangulated",
            counts is not None and len(counts) > 0 and all(c == 3 for c in counts),
            f"{len(counts) if counts else 0} faces",
        )

        indices = mesh.GetFaceVertexIndicesAttr().Get()
        check(
            "index count matches face count",
            indices is not None and counts is not None and len(indices) == 3 * len(counts),
        )
        if indices is not None and points is not None:
            check("all indices in range", max(indices) < len(points) and min(indices) >= 0)

        normals = mesh.GetNormalsAttr().Get()
        check(
            "faceVarying normals authored",
            normals is not None
            and mesh.GetNormalsInterpolation() == UsdGeom.Tokens.faceVarying
            and indices is not None
            and len(normals) == len(indices),
        )

        check("extent authored", bool(mesh.GetExtentAttr().Get()))
        check(
            "subdivisionScheme is none (faceted CAD preserved)",
            mesh.GetSubdivisionSchemeAttr().Get() == UsdGeom.Tokens.none,
        )

        # --- material, resolved across the instance boundary ---
        bound, _ = UsdShade.MaterialBindingAPI(mesh.GetPrim()).ComputeBoundMaterial()
        if check("material binding resolves", bool(bound)):
            shader = bound.ComputeSurfaceSource()[0]
            if check("surface shader found", bool(shader)):
                shader_id = shader.GetIdAttr().Get()
                check("shader is UsdPreviewSurface", shader_id == "UsdPreviewSurface", str(shader_id))
                for attr in ("metallic", "roughness"):
                    val = shader.GetInput(attr)
                    check(f"PBR input '{attr}' authored",
                          val is not None and val.Get() is not None,
                          f"{val.Get() if val else None}")

        # --- collision ---
        check("CollisionAPI applied to mesh", mesh.GetPrim().HasAPI(UsdPhysics.CollisionAPI))
        if check(
            "MeshCollisionAPI applied to mesh",
            mesh.GetPrim().HasAPI(UsdPhysics.MeshCollisionAPI),
        ):
            approx = UsdPhysics.MeshCollisionAPI(mesh.GetPrim()).GetApproximationAttr().Get()
            check("collision approximation authored", approx is not None, str(approx))

    return checks


def report(checks: list[Check]) -> bool:
    for c in checks:
        print(c.line())
    passed = sum(1 for c in checks if c.passed)
    print(f"\n  {passed}/{len(checks)} checks passed")
    return passed == len(checks)
