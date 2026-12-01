"""Find Blender and run Python in it: on this host, with the Windows Blender
from WSL, or on a fleet host through cap. Plain Python, no bpy.

Every run starts Blender with BOOT, which hands a spec to
blender_tools.core.session. The spec names a script file or a module, its
arguments, the folder its outputs go to, and the paths sent with it.
"""

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TIMEOUT = 600.0
LINUX_BLENDER = Path.home() / ".cache/cap/blender/blender-5.3.0-linux-x64/blender"
WINDOWS_BLENDER = Path(r"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe")
WSL_BLENDER = Path("/mnt/c/Program Files/Blender Foundation/Blender 5.3/blender.exe")
REMOTE_RUNS = '"$HOME"/.cache/blender-tools/runs'
BOOT = (
    "import os, sys; sys.dont_write_bytecode = True; "
    "sys.path.insert(0, os.path.abspath({root!r})); "
    "from blender_tools.core import session; session.start()"
)
TAIL = 40


def binary(windows=False):
    """The Windows Blender from WSL when windows is set. Otherwise $BLENDER,
    else Blender 5.3 where the install script or the Windows installer puts
    it, else blender on PATH."""
    if windows:
        if not WSL_BLENDER.is_file():
            sys.exit(f"no Windows Blender at {WSL_BLENDER}")
        return str(WSL_BLENDER)
    if os.environ.get("BLENDER"):
        return os.environ["BLENDER"]
    for path in (LINUX_BLENDER, WINDOWS_BLENDER):
        if path.is_file():
            return str(path)
    found = shutil.which("blender")
    if not found:
        sys.exit("no Blender found: run tools/install-blender.sh or set BLENDER to the binary")
    return found


def is_windows(blender):
    """True for a Windows Blender run from WSL, which takes C:\\ paths."""
    return sys.platform == "linux" and str(blender).lower().endswith(".exe")


def host_path(path, blender):
    """path as the Blender binary sees it."""
    if is_windows(blender):
        out = subprocess.run(
            ["wslpath", "-w", str(path)], capture_output=True, text=True, check=True
        )
        return out.stdout.strip()
    return str(path)


def command(blender, spec, root, window=False, factory=True, blend=None):
    """The Blender command line that runs spec with the code under root."""
    line = [str(blender)]
    if not window:
        line.append("-b")
    if factory:
        line.append("--factory-startup")
    if blend:
        line.append(blend)
    return [
        *line,
        "--python-exit-code",
        "1",
        "--python-expr",
        BOOT.format(root=root),
        "--",
        json.dumps(spec),
    ]


def echo(line):
    print(line, end="", flush=True)


def stream(cmd, show=echo, stdin=None, env=None):
    """Run cmd, hand each line it prints to show, and return its exit code
    and its last TAIL lines, after the last Python traceback when those
    lines no longer hold it.

    Blender writes stderr unbuffered and stdout in blocks, so a traceback
    can come out before hundreds of bake progress lines printed earlier."""
    proc = subprocess.Popen(
        cmd,
        stdin=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        env=env,
    )
    tail, error, since = [], None, 0
    for line in proc.stdout:
        show(line)
        tail = (tail + [line])[-TAIL:]
        if line.startswith("Traceback (most recent call last):"):
            error, since = [], 0
        if error is not None and since < TAIL:
            error.append(line)
        since += 1
    if error and since > TAIL:
        tail = error + ["...\n"] + tail
    return proc.wait(), tail


def _spec(script, module, args, out, sent, timeout, relocate=None):
    return {
        "script": script,
        "module": module,
        "args": [str(a) for a in args],
        "out": out,
        "sent": list(sent),
        "timeout": timeout,
        "relocate": relocate,
    }


def run_local(
    blender,
    *,
    script=None,
    module=None,
    args=(),
    out=None,
    sent=(),
    window=False,
    factory=True,
    blend=None,
    timeout=TIMEOUT,
    show=echo,
    env=None,
):
    """Run script, a file, or module, a module name under ROOT, in Blender on
    this host. Outputs go straight to out. Returns (exit code, last lines)."""
    if out is not None:
        Path(out).mkdir(parents=True, exist_ok=True)
    spec = _spec(
        host_path(Path(script).resolve(), blender) if script else None,
        module,
        args,
        host_path(Path(out).resolve(), blender) if out is not None else None,
        [host_path(Path(p).resolve(), blender) for p in sent],
        timeout,
    )
    cmd = command(
        blender,
        spec,
        host_path(ROOT, blender),
        window=window,
        factory=factory,
        blend=host_path(Path(blend).resolve(), blender) if blend else None,
    )
    return stream(cmd, show, env=env)


class RemoteError(Exception):
    """A fleet host could not take a run, run it, or return its outputs."""


def _cap(host, script):
    if not shutil.which("cap"):
        raise RemoteError("a fleet host needs cap, the fleet's command line")
    return ["cap", "--host", host, "exec", "--", "sh", "-c", script]


def remote_blender(host):
    """The Blender binary on host, installed there first when it is absent."""
    with open(ROOT / "tools/install-blender.sh", "rb") as script:
        proc = subprocess.run(
            _cap(host, "sh -s"), stdin=script, capture_output=True, text=True, errors="replace"
        )
    lines = proc.stdout.strip().splitlines()
    if proc.returncode or not lines:
        raise RemoteError(f"cannot find or install Blender on {host}:\n{proc.stdout}{proc.stderr}")
    return lines[-1]


def _packages():
    return sorted(p for p in ROOT.iterdir() if (p / "__init__.py").is_file())


def _no_cache(info):
    return None if "__pycache__" in Path(info.name).parts else info


def bundle(path, script, sent):
    """Write a tar.gz to path holding code/ with every package under ROOT,
    script/ with script, and in/N/ with each sent path. Returns the spec's
    paths of the script and the sent paths, relative to the bundle."""
    names = []
    with tarfile.open(path, "w:gz") as tar:
        for package in _packages():
            tar.add(package, f"code/{package.name}", filter=_no_cache)
        if script:
            tar.add(script, f"script/{Path(script).name}")
        for i, item in enumerate(sent):
            name = f"in/{i}/{Path(item).resolve().name}"
            tar.add(item, name, filter=_no_cache)
            names.append(name)
    return (f"script/{Path(script).name}" if script else None), names


class Remote:
    """A folder on a fleet host under ~/.cache/blender-tools/runs/ that holds
    the code under ROOT, a script and the sent paths, sent once for any
    number of runs. Removed on close.

    `sent` holds the sent paths as the runs' specs name them, relative to
    the folder, in the order given.
    """

    def __init__(self, host, sent=(), script=None):
        self.host = host
        self.blender = remote_blender(host)
        self.work = f"{REMOTE_RUNS}/{uuid.uuid4().hex[:12]}"
        with tempfile.TemporaryDirectory() as scratch:
            upload = Path(scratch) / "up.tgz"
            self.script, self.sent = bundle(upload, script, sent)
            with open(upload, "rb") as f:
                proc = subprocess.run(
                    _cap(host, f"mkdir -p {self.work} && tar -xzf - -C {self.work}"),
                    stdin=f,
                    capture_output=True,
                    text=True,
                )
        if proc.returncode:
            self.close()
            raise RemoteError(f"cannot send the run to {host}:\n{proc.stderr}")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def run(
        self,
        *,
        module=None,
        args=(),
        out="out",
        blend=None,
        relocate=None,
        timeout=TIMEOUT,
        show=echo,
    ):
        """Run the script, or module, in headless Blender in the folder, its
        outputs going to the subfolder out. blend is a .blend among the sent
        paths to open first. Returns (exit code, last lines)."""
        spec = _spec(self.script, module, args, out, self.sent, timeout, relocate)
        line = shlex.join(command(self.blender, spec, "code", blend=blend))
        script = f"cd {self.work} && mkdir -p {shlex.quote(out)} && {line}"
        return stream(_cap(self.host, script), show)

    def fetch(self, out, into):
        """Copy the subfolder out into the local folder into, then remove it
        from the host."""
        into = Path(into)
        into.mkdir(parents=True, exist_ok=True)
        folder = f"{self.work}/{shlex.quote(out)}"
        with tempfile.TemporaryDirectory() as scratch:
            download = Path(scratch) / "down.tgz"
            with open(download, "wb") as f:
                fetched = subprocess.run(
                    _cap(self.host, f"tar -czf - -C {folder} .; s=$?; rm -rf {folder}; exit $s"),
                    stdout=f,
                    stderr=subprocess.PIPE,
                )
            if fetched.returncode:
                raise RemoteError(
                    f"cannot fetch the outputs from {self.host}:\n{fetched.stderr.decode()}"
                )
            with tarfile.open(download) as tar:
                tar.extractall(into, filter="data")

    def close(self):
        subprocess.run(_cap(self.host, f"rm -rf {self.work}"), capture_output=True)


def run_remote(
    host, *, script=None, module=None, args=(), out, sent=(), timeout=TIMEOUT, show=echo
):
    """Run script or module in headless Blender on the fleet host host and
    copy its outputs into out. Returns (exit code, last lines)."""
    try:
        with Remote(host, sent, script) as remote:
            code, tail = remote.run(module=module, args=args, timeout=timeout, show=show)
            remote.fetch("out", out)
    except RemoteError as e:
        sys.exit(str(e))
    return code, tail


def arguments(argv):
    argv = list(sys.argv[1:] if argv is None else argv)
    split = argv.index("--") if "--" in argv else len(argv)
    own, rest = argv[:split], argv[split + 1 :]
    parser = argparse.ArgumentParser(
        prog="blender",
        description="Run a Python script in Blender 5.3, headless or with a window, "
        "on this host, in the Windows Blender from WSL, or on a fleet host, and "
        "return what it writes to its output folder. Arguments after -- go to "
        "the script, which reads them from sys.argv after its own '--'.",
    )
    parser.add_argument("script", type=Path, help="the Python file to run")
    parser.add_argument(
        "--out",
        type=Path,
        help="the folder the script's outputs come back to "
        "(default: SCRIPT-out in the current folder)",
    )
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--host", help="run on this fleet host, through cap")
    where.add_argument("--windows", action="store_true", help="run the Windows Blender, from WSL")
    parser.add_argument(
        "--window", action="store_true", help="open a window; quits after the script"
    )
    parser.add_argument(
        "--user",
        action="store_true",
        help="start with the user's preferences and extensions, not factory settings",
    )
    parser.add_argument("--blend", type=Path, help="a .blend to open first")
    parser.add_argument(
        "--send",
        type=Path,
        action="append",
        default=[],
        metavar="PATH",
        help="a file or folder the script reads; repeatable. With --host it is copied there",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=TIMEOUT,
        help=f"seconds a window run may take before Blender is closed (default {TIMEOUT:g})",
    )
    args = parser.parse_args(own)
    if args.host and (args.window or args.user or args.blend):
        parser.error("--host runs headless with factory settings and no --blend")
    if not args.script.is_file():
        parser.error(f"no script at {args.script}")
    for path in args.send:
        if not path.exists():
            parser.error(f"nothing to send at {path}")
    args.out = (args.out or Path.cwd() / f"{args.script.stem}-out").resolve()
    return args, rest


def returned(out):
    """The files under out, relative to it."""
    return sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file())


def main(argv=None):
    args, rest = arguments(argv)
    if args.host:
        code, _ = run_remote(
            args.host,
            script=args.script,
            args=rest,
            out=args.out,
            sent=args.send,
            timeout=args.timeout,
        )
    else:
        code, _ = run_local(
            binary(windows=args.windows),
            script=args.script,
            args=rest,
            out=args.out,
            sent=args.send,
            window=args.window,
            factory=not args.user,
            blend=args.blend,
            timeout=args.timeout,
        )
    print(f"blender: exit {code}; outputs in {args.out}:")
    for name in returned(args.out):
        print(f"  {name}")
    sys.exit(code)
