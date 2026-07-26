"""Triangles in, simulation-ready OpenUSD out.

Two files rather than one, which is the part that makes it "sim-ready" instead
of "a mesh in a USD wrapper":

    <name>_asset.usda   geometry + PBR material + collider. Reusable.
    <name>_scene.usda   physics scene + instanceable references to the asset,
                        each carrying its own rigid-body and mass state.

Splitting them is what lets a hundred instances of the same part share one
prototype in memory, and it keeps the simulation semantics in the file instead
of in whatever script happened to build the stage.

Mass properties come from the *B-rep*, not the mesh: the exact analytic volume
and centre of mass are known before tessellation throws precision away, so a
coarse visual mesh never degrades the physics.
"""

from __future__ import annotations

import os

from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade, Vt

from .cad import Mesh

# A plausible engineering default; the CLI can override it.
STEEL_DENSITY = 7850.0  # kg/m^3


def _flat_indices(mesh: Mesh) -> list[int]:
    out: list[int] = []
    for a, b, c in mesh.triangles:
        out.extend((a, b, c))
    return out


def author_asset(
    path: str,
    mesh: Mesh,
    name: str = "Part",
    diffuse: tuple[float, float, float] = (0.55, 0.57, 0.60),
    metallic: float = 1.0,
    roughness: float = 0.35,
    collision_approximation: str = "convexHull",
) -> str:
    """Write the reusable asset layer: Mesh + UsdPreviewSurface + collider."""
    if os.path.exists(path):
        os.remove(path)

    stage = Usd.Stage.CreateNew(path)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)

    root = UsdGeom.Xform.Define(stage, f"/{name}")
    stage.SetDefaultPrim(root.GetPrim())

    geom = UsdGeom.Mesh.Define(stage, f"/{name}/geom")
    geom.CreatePointsAttr(Vt.Vec3fArray([Gf.Vec3f(*p) for p in mesh.points]))
    geom.CreateFaceVertexIndicesAttr(Vt.IntArray(_flat_indices(mesh)))
    geom.CreateFaceVertexCountsAttr(Vt.IntArray([3] * len(mesh.triangles)))

    # Tessellated CAD is faceted by definition -- asking a subdivision scheme
    # to smooth it would silently round off the very edges the tolerance was
    # chosen to preserve.
    geom.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)

    normals: list[Gf.Vec3f] = []
    for n in mesh.triangle_normals():
        normals.extend([Gf.Vec3f(*n)] * 3)  # faceVarying: one per corner
    geom.CreateNormalsAttr(Vt.Vec3fArray(normals))
    geom.SetNormalsInterpolation(UsdGeom.Tokens.faceVarying)

    bmin, bmax = mesh.bbox
    geom.CreateExtentAttr(Vt.Vec3fArray([Gf.Vec3f(*bmin), Gf.Vec3f(*bmax)]))

    # --- PBR material (metallic/roughness workflow) ---
    material = UsdShade.Material.Define(stage, f"/{name}/Looks/{name}Mat")
    shader = UsdShade.Shader.Define(stage, f"/{name}/Looks/{name}Mat/PreviewSurface")
    shader.CreateIdAttr("UsdPreviewSurface")
    shader.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*diffuse))
    shader.CreateInput("metallic", Sdf.ValueTypeNames.Float).Set(metallic)
    shader.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(roughness)
    material.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
    UsdShade.MaterialBindingAPI.Apply(geom.GetPrim()).Bind(material)

    # --- collision ---
    # The collider lives on the asset because it is a property of the part,
    # not of where the part happens to be placed.
    UsdPhysics.CollisionAPI.Apply(geom.GetPrim())
    mesh_collision = UsdPhysics.MeshCollisionAPI.Apply(geom.GetPrim())
    mesh_collision.CreateApproximationAttr(collision_approximation)

    stage.GetRootLayer().Save()
    return path


def author_scene(
    path: str,
    asset_path: str,
    mass_kg: float,
    center_of_mass: tuple[float, float, float],
    name: str = "Part",
    placements: list[tuple[float, float, float]] | None = None,
    gravity: float = 9.81,
) -> str:
    """Write the scene layer: physics scene + instanceable part references."""
    if os.path.exists(path):
        os.remove(path)

    placements = placements or [(0.0, 0.0, 0.0)]

    stage = Usd.Stage.CreateNew(path)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)

    world = UsdGeom.Xform.Define(stage, "/World")
    stage.SetDefaultPrim(world.GetPrim())

    physics_scene = UsdPhysics.Scene.Define(stage, "/World/PhysicsScene")
    physics_scene.CreateGravityDirectionAttr(Gf.Vec3f(0.0, 0.0, -1.0))
    physics_scene.CreateGravityMagnitudeAttr(gravity)

    # Static ground so a dropped instance has something to land on.
    ground = UsdGeom.Cube.Define(stage, "/World/Ground")
    ground.GetSizeAttr().Set(1.0)
    UsdGeom.Xformable(ground).AddScaleOp().Set(Gf.Vec3f(4.0, 4.0, 0.05))
    UsdGeom.Xformable(ground).AddTranslateOp().Set(Gf.Vec3d(0.0, 0.0, -0.025))
    UsdPhysics.CollisionAPI.Apply(ground.GetPrim())

    relative_asset = "./" + os.path.basename(asset_path)

    for i, (x, y, z) in enumerate(placements):
        prim_path = f"/World/{name}_{i:02d}"
        instance = UsdGeom.Xform.Define(stage, prim_path)
        instance.GetPrim().GetReferences().AddReference(relative_asset)
        instance.AddTranslateOp().Set(Gf.Vec3d(x, y, z))

        # Rigid body and mass belong on the instance root, outside the shared
        # prototype -- every instance falls independently but reuses one mesh.
        UsdPhysics.RigidBodyAPI.Apply(instance.GetPrim())
        mass_api = UsdPhysics.MassAPI.Apply(instance.GetPrim())
        mass_api.CreateMassAttr(mass_kg)
        mass_api.CreateCenterOfMassAttr(Gf.Vec3f(*center_of_mass))

        instance.GetPrim().SetInstanceable(True)

    stage.GetRootLayer().Save()
    return path
