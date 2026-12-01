"""What every addon in this repository shares and that is not one addon's
own work: running Blender, the Blender side of a run, the job a shell
command hands to Blender, the parts of a panel, contact sheets, window screenshots, rendered test
fixtures, footage turned into a plate, the build's installer, the lens, and
the solve's space: the scene keys every step stores, the solved cameras and
tracks, planes and rays. The contract names each step's keys and roles and
the set revision, so one extension clears or follows another's step from
Blender data alone. Lighting holds the key light, the room world and the
fixed sun a scene keeps before the light step fits its own.

Modules without bpy (runner, job, report, plate, ingest, install, lens,
plane, rays, geometry, options) import outside Blender. The others run
inside it.
"""
