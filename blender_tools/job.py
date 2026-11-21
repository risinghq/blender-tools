"""A job: one step a shell command hands to headless Blender, and the rules
every step keeps.

The command side calls run(): it starts MODULE in Blender with the job JSON
as its one argument, shows the lines meant for the user, and exits as the
step did. The Blender side ends MODULE with main(COMMANDS), which runs
COMMANDS[job["command"]] and writes the report it returns to job["report"].

Lines meant for the user start with PREFIX; run() shows those and hides
Blender's own log. A step that refuses calls refuse() before it changes any
file, and the command exits with REFUSED. Plain Python, no bpy.
"""

import json
import sys

from . import report as reports
from . import runner

PREFIX = "blender-tools: "
REFUSED = 2


def say(message):
    print(PREFIX + message, flush=True)


def refuse(message):
    say(f"refused: {message}")
    sys.exit(REFUSED)


def main(commands):
    """Run the job in sys.argv after "--" and write its report. A
    ValueError from the step is a refusal."""
    job = json.loads(sys.argv[sys.argv.index("--") + 1])
    try:
        report = commands[job["command"]](job)
    except ValueError as e:
        refuse(str(e))
    reports.write(job["report"], report)
    say(f"report {job['report']}")


def _shown(line):
    if line.startswith(PREFIX):
        print(line[len(PREFIX) :], end="", flush=True)


def run(prog, module, spec, blend=None, blender=None):
    """Run the job spec through MODULE in headless Blender on this host, on
    the .blend blend if given.

    Exits with REFUSED when the step refused, and with a message and
    Blender's last lines when Blender failed.
    """
    blender = blender or runner.binary()
    code, tail = runner.run_local(
        blender, module=module, args=[json.dumps(spec)], blend=blend, show=_shown
    )
    if code == REFUSED:
        sys.exit(REFUSED)
    if code != 0:
        sys.stderr.write("".join(tail))
        sys.exit(f"{prog}: Blender exited with {code}")
