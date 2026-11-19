# Blender and asset scripts

- Blender runs headless only: `blender -b --python scripts/<name>.py -- <args>`. Never open the GUI, never describe manual Blender steps.
- Scripts are deterministic: same parameter file in, same glTF out. No random without a fixed seed.
- All dimensions come from the single parameter file; scripts hold no magic numbers. Each parameter notes a source URL or `assumption`.
- Export glTF/GLB with explicit settings in code; keep Blender-version-specific calls isolated in one module.
- Python style: type hints, small functions, no global state beyond the Blender `bpy` context.
- Fail loudly: non-zero exit on any error so `make` stops.
