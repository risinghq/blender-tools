"""What every addon in this repository shares and that is not one addon's
own work: running Blender, the Blender side of a run, the job a shell
command hands to Blender, contact sheets, window screenshots, rendered test
fixtures, footage turned into a plate, and the build's installer.

Modules without bpy (runner, job, report, plate, ingest, install) import
outside Blender. The others run inside it.
"""
