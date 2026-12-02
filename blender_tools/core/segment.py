"""Masks of an object clicked on one frame, followed through the frames
after it by SAM 2.1 Hiera-Tiny's video tracker. Plain numpy and
onnxruntime, no bpy.

The model is the ONNX export of facebook/sam2.1-hiera-tiny with its memory
modules, at a pinned revision of square-zero-labs/sam2.1-tiny-video-onnx
(Apache-2.0). Its model card describes the tracking loop Tracker runs, and
transformers' Sam2VideoModel is the reference it was checked against.
"""

import hashlib
import json
import shutil
import urllib.request
from collections import deque
from pathlib import Path

import numpy as np

from . import wheels

MISSING = (
    "Mattes need the onnxruntime wheel: install the Set from Footage extension, "
    "or run uv sync in the checkout"
)
REPO = "https://huggingface.co/square-zero-labs/sam2.1-tiny-video-onnx/resolve"
REVISION = "3b2984dd865f6e9d2cc6aed0be6a5a5c2eb352ce"
FILES = {
    "constants.json": "172edc70e892aab0aef6caedf97b8e4091fbf6c5d26dac5fd9ea69d093d927d3",
    "onnx/vision_encoder.onnx": "aa7a8542942f042e235a993a1ab0ccf5f049918500577802a7f10ec1b39bb873",
    "onnx/mask_decoder.onnx": "0461896de3db00936fe1643506f129d71cb6d5d2ae15754811756b7ea1b070c6",
    "onnx/memory_attention.onnx": (
        "791e648ce8f5ef91ad00ba06e83066ff261ae5a645f0b042b4f46a89fd054baf"
    ),
    "onnx/memory_encoder.onnx": "580d246c109de88838f600ba7c1c0d03d1fe267f7641b06f8c88c5f0dc5834cd",
    "onnx/pointer_tpos.onnx": "7e71df1d75dba09bc18dd4ae745c2a2cceebdd14d84eadea2fe65d0205f101fc",
}
# memory_attention takes a fixed bank: 7 frame memories and 16 object
# pointers, as the export was validated. A shorter bank is padded by
# repeating its last entry: the newest memory, and the oldest pointer.
MEMORIES = 7
POINTERS = 16


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch_model(folder, show=print):
    """The folder holding the model's files, each downloaded once at the
    pinned revision and checked against its SHA-256."""
    folder = Path(folder) / f"sam2.1-tiny-{REVISION[:8]}"
    for name, sha256 in FILES.items():
        path = folder / name
        if path.exists() and _sha256(path) == sha256:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        show(f"downloading SAM 2.1 {name}")
        partial = path.with_name(path.name + ".part")
        url = f"{REPO}/{REVISION}/{name}"
        with urllib.request.urlopen(url) as response, partial.open("wb") as f:
            shutil.copyfileobj(response, f)
        if _sha256(partial) != sha256:
            partial.unlink()
            raise RuntimeError(f"SAM 2.1 {name} does not match its pinned SHA-256")
        partial.replace(path)
    return folder


def resize_taps(size_in, size_out):
    """The taps that resample a row of size_in samples to size_out with a
    triangle filter, widened when shrinking so every input sample counts:
    (size_out, k) indices into the row and their weights."""
    scale = size_in / size_out
    support = max(scale, 1.0)
    centres = (np.arange(size_out) + 0.5) * scale - 0.5
    first = np.floor(centres - support).astype(np.int64) + 1
    indices = first[:, None] + np.arange(int(np.ceil(2 * support)) + 1)
    weights = np.clip(1 - np.abs(indices - centres[:, None]) / support, 0, None)
    weights[(indices < 0) | (indices >= size_in)] = 0
    weights /= weights.sum(axis=1, keepdims=True)
    return np.clip(indices, 0, size_in - 1), weights.astype(np.float32)


def resize(image, rows, columns):
    """image, (height, width) or (height, width, channels), resampled by
    the rows' and the columns' taps. Gathers taps rather than multiplying
    by a dense matrix: Blender's numpy has no optimised BLAS, and a frame's
    matrix product there takes a second."""

    def along_first(values, taps):
        indices, weights = taps
        shape = weights.shape + (1,) * (values.ndim - 1)
        return (values[indices] * weights.reshape(shape)).sum(axis=1)

    shrunk = along_first(image, rows)
    return along_first(shrunk.swapaxes(0, 1), columns).swapaxes(0, 1)


class Tracker:
    """Runs the model's five graphs on the CPU. One Tracker follows any
    number of objects, one track() at a time."""

    def __init__(self, folder):
        (ort,) = wheels.load(("onnxruntime",), MISSING)
        folder = Path(folder)
        constants = json.loads((folder / "constants.json").read_text())
        self.size = constants["image_size"]
        self.mean = np.array(constants["image_mean"], np.float32)
        self.std = np.array(constants["image_std"], np.float32)
        self.temporal = np.array(constants["memory_temporal_positional_encoding"], np.float32)
        self.temporal = self.temporal.reshape(MEMORIES, 1, 1, -1)
        options = ort.SessionOptions()
        options.log_severity_level = 3
        self.graphs = {
            name: ort.InferenceSession(
                str(folder / "onnx" / f"{name}.onnx"), options, ["CPUExecutionProvider"]
            )
            for name in (
                "vision_encoder",
                "mask_decoder",
                "memory_attention",
                "memory_encoder",
                "pointer_tpos",
            )
        }
        self.frame = None

    def _run(self, name, **inputs):
        graph = self.graphs[name]
        names = [o.name for o in graph.get_outputs()]
        return dict(zip(names, graph.run(names, inputs), strict=True))

    def _encode(self, srgb):
        """The encoder's features of a (height, width, 3) sRGB frame, rows
        from the top, in 0..1."""
        height, width = srgb.shape[:2]
        if self.frame != (height, width):
            self.frame = (height, width)
            self.shrink = (resize_taps(height, self.size), resize_taps(width, self.size))
            self.grow = (resize_taps(self.size, height), resize_taps(self.size, width))
        image = resize(srgb.astype(np.float32), *self.shrink)
        pixels = ((image - self.mean) / self.std).transpose(2, 0, 1)[None]
        return self._run("vision_encoder", pixel_values=np.ascontiguousarray(pixels))

    def _mask(self, logits):
        return resize(logits[0, 0], *self.grow) > 0

    def _memory(self, features, decoded, clicked):
        out = self._run(
            "memory_encoder",
            feats2=features["feats2"],
            high_res_mask=decoded["high_res_mask"],
            object_score_logits=decoded["object_score_logits"].reshape(1, 1),
            binarize=np.array(1.0 if clicked else 0.0, np.float32),
        )
        return out["memory_tokens"], out["memory_pos"]

    def _conditioned(self, features, seed, recent, pointers, step, span):
        """feats2 attended to the seed's memory, the recent frames' and the
        object pointers, step frames after the seed. recent is [(offset,
        (tokens, pos))] oldest first; pointers is [(offset, pointer)]
        newest first; span is the offset the pointers' encoding counts as
        1."""
        bank = [(seed[0], seed[1] + self.temporal[-1])]
        for offset, (tokens, pos) in recent:
            bank.append((tokens, pos + self.temporal[offset - 1]))
        bank += [bank[-1]] * (MEMORIES - len(bank))
        offsets = np.array([step, *(o for o, _ in pointers)], np.float32) / span
        vectors = [seed[2], *(v for _, v in pointers)]
        pointer_pos = self._run("pointer_tpos", normalized_diffs=offsets)["pointer_pos"]
        stacked = np.concatenate(vectors).reshape(-1, 1, 4, 64).transpose(0, 2, 1, 3)
        stacked = stacked.reshape(-1, 1, 64)
        stacked_pos = np.repeat(pointer_pos, 4, axis=0)[:, None, :]
        padding = POINTERS * 4 - len(stacked)
        stacked = np.concatenate([stacked, np.tile(stacked[-4:], (padding // 4, 1, 1))])
        stacked_pos = np.concatenate([stacked_pos, np.tile(stacked_pos[-4:], (padding // 4, 1, 1))])
        memory = np.concatenate([t for t, _ in bank] + [stacked])
        memory_pos = np.concatenate([p for _, p in bank] + [stacked_pos])
        feats2 = features["feats2"].reshape(1, 256, -1).transpose(2, 0, 1)
        pos = features["vision_pos_embed"].reshape(1, 256, -1).transpose(2, 0, 1)
        return self._run(
            "memory_attention",
            current_vision_features=np.ascontiguousarray(feats2),
            current_vision_position_embeddings=np.ascontiguousarray(pos),
            memory=memory.astype(np.float32),
            memory_pos=memory_pos.astype(np.float32),
        )["conditioned_feats"]

    def _decode(self, features, feats2, points, labels):
        return self._run(
            "mask_decoder",
            feats0=features["feats0"],
            feats1=features["feats1"],
            feats2_cond=feats2,
            input_points=np.asarray(points, np.float32).reshape(1, 1, -1, 2),
            input_labels=np.asarray(labels, np.int32).reshape(1, 1, -1),
        )

    def track(self, frames, points, labels, length):
        """Yield a (height, width) bool mask for each frame of frames, an
        iterable of (height, width, 3) sRGB arrays, rows from the top, in
        0..1. points are pixels (x, y) from the first frame's top left, each
        with label 1 on the object, 0 off it, or 2 and 3 for a box's top
        left and bottom right corners. length is the frame count of the
        whole clip, which scales the object pointers' offsets as SAM 2
        does."""
        span = max(min(length, POINTERS) - 1, 1)
        frames = iter(frames)
        first = next(frames)
        height, width = first.shape[:2]
        scale = np.array([self.size / width, self.size / height], np.float32)
        features = self._encode(first)
        decoded = self._decode(
            features, features["feats2_no_mem"], np.asarray(points) * scale, labels
        )
        yield self._mask(decoded["high_res_mask"])
        seed = (*self._memory(features, decoded, True), decoded["object_pointer"][0])
        memories = deque(maxlen=MEMORIES - 1)
        vectors = deque(maxlen=POINTERS - 1)
        for step, frame in enumerate(frames, 1):
            features = self._encode(frame)
            recent = [(step - f, m) for f, m in memories]
            pointers = [(step - f, v) for f, v in vectors]
            conditioned = self._conditioned(features, seed, recent, pointers, step, span)
            decoded = self._decode(features, conditioned, [[0.0, 0.0]], [-1])
            yield self._mask(decoded["high_res_mask"])
            memories.append((step, self._memory(features, decoded, False)))
            vectors.appendleft((step, decoded["object_pointer"][0]))
