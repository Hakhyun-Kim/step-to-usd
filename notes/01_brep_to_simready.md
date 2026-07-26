# B-rep to SimReady: what the conversion actually has to decide

Notes taken while building this pipeline. The short version: "STEP to USD" is
not a format conversion, it is a sequence of engineering decisions that a
format converter would have to make on your behalf and mostly get wrong.

## 1. The two formats do not describe the same kind of thing

A STEP file stores **boundary representation**: a solid is a closed shell of
faces, and each face is an exact analytic or NURBS surface with a trimming
loop. A cylinder is a cylinder — one face, exact to machine precision, valid
at any zoom.

USD stores **polygon meshes**. A cylinder is however many quads you decided to
spend on it.

So going B-rep -> mesh is lossy in a way that has a dial on it, and going the
other direction is not possible at all without surface reconstruction. Every
downstream consumer — renderer, physics engine, learning pipeline — sees only
what the dial was set to.

The bracket used here has 35 faces in B-rep. At a 0.1 mm tolerance that becomes
3,050 triangles. Both describe the same part; only one of them knows it is a
cylinder.

## 2. Tessellation tolerance is two knobs, not one

OCCT's `BRepMesh_IncrementalMesh` takes both a **linear deflection** (how far a
chord may sit from the true surface) and an **angular deflection** (how much
the normal may turn between adjacent segments). Measured on the bracket:

| linear deflection (mm) | triangles | volume error vs exact |
|---|---|---|
| 2.0 | 2,000 | −0.137% |
| 1.0 | 2,000 | −0.137% |
| 0.5 | 2,000 | −0.137% |
| 0.2 | 2,514 | −0.070% |
| 0.1 | 3,050 | −0.017% |
| 0.05 | 4,308 | −0.030% |
| 0.02 | 8,916 | −0.015% |

The first three rows are identical. Above ~0.5 mm the angular deflection
(0.5 rad) is the binding constraint and the linear tolerance does nothing.
A conversion service that exposes only "quality: low/medium/high" and maps it
to linear deflection alone will silently ignore half of what it was asked for.

The error is negative throughout, which is the physically expected direction:
chords cut *inside* a convex curved surface, so a coarse mesh under-fills the
part. Convergence is not strictly monotonic — remeshing shifts where chords
land, so 0.05 scores slightly worse than 0.1 here.

## 3. Mass properties should come from the B-rep, not the mesh

This is the one that seems obvious in hindsight. The exact volume and centre of
mass are available analytically from `BRepGProp` *before* tessellation. If you
instead compute mass from the triangle soup, you have coupled your physics to
your visual level of detail: drop the mesh resolution to save memory and the
part quietly gets lighter.

Here: exact volume 104.1564 cm³, so 0.8176 kg at steel density, and centre of
mass at (0.060, 0.040, 0.0075) m — low in Z because most of the mass is the
plate rather than the boss. Those numbers are authored into USD and do not
change when the tessellation tolerance does.

The mesh volume is still worth computing, for two reasons: as the accuracy
metric in the table above, and as a **winding check**. Signed volume by the
divergence theorem comes out negative if the normals point inward, which is
exactly what happens if you forget that an OCCT face tagged `TopAbs_REVERSED`
describes the same surface with the opposite outward direction and needs its
triangle winding flipped.

## 4. Units are a correctness bug waiting to happen

Mechanical STEP is nearly always millimetres. USD physics wants metres and
declares it in stage metadata (`metersPerUnit`). A 120 mm bracket that arrives
in a simulator as a 120 m bracket will still render, still collide, and still
be completely wrong — and gravity will make it look almost plausible.

Volume and area do not scale linearly with the unit factor either (×10⁻⁹ and
×10⁻⁶ for mm→m), which is an easy place to lose three orders of magnitude in
a mass calculation.

## 5. What makes the output "sim-ready" rather than "a mesh in USD"

Geometry alone is not enough. The file has to carry:

- **A physics scene** — gravity direction and magnitude.
- **Colliders** on the geometry, with an explicit approximation. The default
  here is `convexHull`, which is fast but *fills in the bore and bolt holes* —
  fine for a part that only needs to not fall through the floor, wrong for one
  that needs a bolt to pass through it. `convexDecomposition` is the honest
  choice for concave parts and costs more. This is a per-use-case decision the
  pipeline should surface, not bury.
- **Rigid-body and mass state**, and crucially on the *instance root*, not
  inside the shared prototype — otherwise every copy shares one body.
- **A material** with a real shading model. `UsdPreviewSurface` with
  metallic/roughness is the portable PBR baseline.
- **Asset/scene separation.** The part is authored once as a referenceable
  asset layer; the scene references it `instanceable = true`. Three instances,
  one prototype in memory. This is what makes a scene with a thousand
  fasteners tractable.

## 6. What this pipeline still does not do

- **Assemblies.** It reads `OneShape()` — a single fused solid. Real STEP
  files carry a product structure with per-part names, transforms, and colours,
  which needs `STEPCAFControl_Reader` and an XCAF document, and would map to a
  USD prim hierarchy rather than one mesh.
- **Per-face materials.** One material per part.
- **UVs.** No texture coordinates are generated, so textured PBR is out.
- **Actual simulation.** Validation here re-opens the file and proves the
  schemas, bindings and instancing resolve; it does not step a solver. That
  needs a physics runtime, and the point of this repo was to keep the output
  plain USD that opens anywhere.
