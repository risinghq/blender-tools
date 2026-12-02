"""Modules from the wheels an extension bundles. Blender installs those
wheels with the extension. A run from the checkout finds the packages in
the checkout's .venv instead."""

import importlib
import sys
from pathlib import Path


def _import(names):
    return [importlib.import_module(n) for n in names]


def load(names, missing):
    """The modules named names. missing is the ValueError's message when
    one is not installed. The checkout's .venv goes after Blender's own
    packages, so Blender's numpy stays."""
    try:
        return _import(names)
    except ImportError:
        pass
    root = Path(__file__).resolve().parents[2]
    found = sorted(root.glob(".venv/lib/python3*/site-packages"))
    if not found:
        raise ValueError(missing)
    if str(found[-1]) not in sys.path:
        sys.path.append(str(found[-1]))
    try:
        return _import(names)
    except ImportError:
        raise ValueError(missing) from None
