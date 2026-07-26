# step-to-usd

Convert a **STEP** file (CAD B-rep) into a **simulation-ready OpenUSD** asset and
scene — geometry, PBR material, colliders, and mass properties — then re-open
the result from disk and prove it carries the semantics.

OpenCASCADE for the CAD side, `pxr` for the USD side. No Omniverse, no Isaac Sim,
no external asset files: the test part is generated from code.

```
STEP (B-rep)  ->  topology + exact mass properties
              ->  tessellation (tolerance-controlled)
              ->  USD asset layer   (Mesh + UsdPreviewSurface + collider)
              ->  USD scene layer   (physics scene + instanceable references
                                     with per-instance rigid body & mass)
              ->  validation by re-reading the files
```

## Quickstart

```bash
python -m venv .venv && .venv/Scripts/activate      # or source .venv/bin/activate
pip install -r requirements.txt

python scripts/00_make_sample_step.py               # writes output/bracket.step
python scripts/01_tessellation_study.py             # tolerance vs accuracy table
python scripts/02_convert_and_validate.py           # full pipeline + 28 checks
```

Or on your own file:

```bash
python -m step_to_usd.cli part.step -o output -n Part --deflection 0.05 --instances 3
```

## What it produces

From a 120 × 80 × 32 mm steel bracket (plate, filleted central boss, through
bore, four bolt holes — 35 B-rep faces):

```
[1/4] reading output/bracket.step
      B-rep topology: solids=1 shells=1 faces=35 edges=148 vertices=296
      exact volume: 104.16 cm^3  surface: 262.1 cm^2
      mass @ 7850 kg/m^3: 0.8176 kg
[2/4] tessellating (linear deflection 0.1 mm)
      2,204 points  3,050 triangles  degenerate: 0
      size: 0.120 x 0.080 x 0.032 m
[3/4] authoring USD
[4/4] validating authored files from disk
      28/28 checks passed
```

The scene layer is small and readable, because the geometry lives in the
referenced asset:

```usda
def Xform "Bracket_00" (
    prepend apiSchemas = ["PhysicsRigidBodyAPI", "PhysicsMassAPI"]
    instanceable = true
    prepend references = @./bracket_asset.usda@
)
{
    point3f physics:centerOfMass = (0.06, 0.04, 0.00753913)
    float physics:mass = 0.8176278
    double3 xformOp:translate = (0, 0, 0.25)
}
```

Three instances, one prototype in memory.

## Design decisions worth stating

**Mass comes from the B-rep, not the mesh.** Volume and centre of mass are
computed analytically before tessellation. Otherwise physics is coupled to
visual level of detail — drop the mesh resolution and the part gets lighter.

**Millimetres in, metres out.** Mechanical STEP is nearly always mm; USD physics
wants m and declares it in stage metadata. Volume scales by 10⁻⁹, not 10⁻³.

**Face orientation is handled explicitly.** An OCCT face tagged `TopAbs_REVERSED`
describes the same surface with the opposite outward direction; its triangle
winding is flipped. The signed mesh volume coming out *positive* is the proof
this is right — it would be negative if normals pointed inward.

**Asset and scene are separate layers.** Colliders and material belong to the
part; rigid-body and mass state belong to each placement, on the instance root
rather than inside the shared prototype.

**`subdivisionScheme = none`.** Tessellated CAD is faceted on purpose; letting
a subdivision scheme smooth it would round off the edges the tolerance was
chosen to preserve.

## Tolerance vs accuracy

`scripts/01_tessellation_study.py`, measured against the analytic volume:

| linear deflection (mm) | triangles | volume error |
|---|---|---|
| 2.0 / 1.0 / 0.5 | 2,000 | −0.137% |
| 0.2 | 2,514 | −0.070% |
| 0.1 | 3,050 | −0.017% |
| 0.05 | 4,308 | −0.030% |
| 0.02 | 8,916 | −0.015% |

The three coarsest rows are identical because the 0.5 rad **angular** deflection
is the binding constraint there, not the linear one — a converter exposing a
single "quality" slider mapped to linear deflection would silently ignore half
the request. Full reasoning in [notes/01_brep_to_simready.md](notes/01_brep_to_simready.md).

## Not covered

Stated plainly so the scope is not overread:

- **Assemblies** — reads `OneShape()`, one fused solid. Real product structure
  (per-part names, transforms, colours) needs `STEPCAFControl_Reader` + XCAF
  and would map to a USD prim hierarchy.
- **Per-face materials**, **UVs / textures**.
- **Concave colliders** — default approximation is `convexHull`, which fills in
  the bore and bolt holes. `convexDecomposition` is the honest choice for parts
  where those matter; it is a constructor argument, not a default.
- **Actual simulation** — validation proves the schemas, bindings and instancing
  resolve when the file is re-read. It does not step a solver.
- **Other input formats** — STEP only. No GLB / STL / IGES yet.

## Layout

```
step_to_usd/
  cad.py        STEP read, B-rep topology, exact mass properties, tessellation
  usd.py        asset layer (Mesh + material + collider), scene layer (physics)
  validate.py   re-read the authored files and check 28 properties
  cli.py        end-to-end command line
scripts/
  00_make_sample_step.py     generate the test part (no binary assets in repo)
  01_tessellation_study.py   tolerance vs triangle count vs volume error
  02_convert_and_validate.py full pipeline
notes/
  01_brep_to_simready.md     what the conversion has to decide, and why
```
