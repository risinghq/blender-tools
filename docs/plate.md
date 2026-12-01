# Turn footage into a plate

```sh
bin/ingest clip.mp4 --out plate/
```

A plate is a folder that holds a constant-rate numbered image sequence and
`plate.json`, a report of what the footage says about itself. Without `--out`
the plate goes to a `clip-plate` folder next to the footage. The folder must be
new or empty, or hold an earlier plate: otherwise the command exits with status
2 and changes nothing.

- The frames are PNG, or EXR in linear Rec.709 when the source has more than 8
  bits per channel. Rotation metadata is applied, so a phone held upright gives
  upright frames.
- The output rate is the source's own, or `--rate`. When a source's frame
  durations vary, frames are repeated or dropped to hold that rate.
- ffmpeg and ffprobe must be on `PATH`.

`plate.json` describes the source, its colour, the device and lens, and the
plate; [reports.md](reports.md#plate-report) lists its keys.
