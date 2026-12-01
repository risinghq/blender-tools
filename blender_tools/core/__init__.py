"""What every addon in this repository shares and that is not one addon's
own work: running Blender, the Blender side of a run, the job a shell
command hands to Blender, the parts of a panel, contact sheets, window screenshots, rendered test
fixtures, footage turned into a plate, the build's installer, the lens, and
the solve's space: the scene keys every step stores, the solved cameras and
tracks, planes and rays.

Modules without bpy (runner, job, report, plate, ingest, install, lens,
plane, rays, geometry, options) import outside Blender. The others run
inside it.
"""
