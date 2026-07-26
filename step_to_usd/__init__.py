"""STEP (CAD B-rep) -> simulation-ready OpenUSD.

The pipeline is three separable stages, one module each:

    cad.py       read STEP, inspect B-rep topology, tessellate to triangles
    usd.py       author a USD stage: Mesh + UsdShade material + UsdPhysics
    validate.py  re-open the authored file and prove it carries the semantics

Nothing here depends on Omniverse or Isaac Sim -- pxr and OCCT only.
"""

__all__ = ["cad", "usd", "validate"]
__version__ = "0.1.0"
