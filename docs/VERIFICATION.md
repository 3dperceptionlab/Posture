# Recorder verification — 18 December 2026

This branch has no Python package dependencies. The runtime server was launched
directly with the host's Python 3.14 and `--no-browser`, using a private temporary
recording destination. Docker was used only as a disposable browser test harness;
it is not part of the recorder or its installation/runtime requirements.

## Standard-library tests

```text
python -m unittest discover -s tests -v
14 tests passed
```

Checks cover Windows-safe path components, unique session directories, original
label preservation, ordered/idempotent binary blocks, conflicting byte ranges,
manifest-write failure recovery, verification before final rename, idempotent
finalization, partial sessions, interrupted-session recovery, symlink/path escape
rejection, invalid configuration, corrupt manifest handling, local Host/origin/
token restrictions, asset confinement, malformed JSON, chunk limits, playback
byte ranges and attachment downloads.

Both Python source files were also parsed using Python 3.10 syntax rules. This
checks syntax compatibility; it is not an execution test on every Python version.

## Browser and saved-file checks

Headless Chromium exercised the real JavaScript MediaRecorder and native Python
HTTP server. Simulated USB sources were animated canvas MediaStreams at 640×360,
25 FPS. Permission-gated device labels included an integrated camera and two
devices containing `webcam`, to check default selection and device uniqueness.

- Add/remove cameras, prefer distinct webcam sources, open previews and report
  actual negotiated settings.
- Record two independent WebM streams with shared start/stop controls, a recording
  indicator, elapsed clock and disk-transfer feedback. Observed command offsets
  differed by about 0.1 ms at start and 0.7 ms at stop in this test. These are
  command timings, not exposure synchronization or performance guarantees.
- Replay a saved recording in the browser and read HTTP byte ranges.
- Force upload failures, automatically stop the recording group, retain pending
  browser chunks and successfully save both cameras after an explicit retry.
- Simulate a disconnected camera, stop the group, retain both files and record
  a partial status with a camera-specific error.
- Record one camera and three cameras independently. Changing requested capture
  settings requires reopening cameras before the next recording.
- Verify history after page reload, device cleanup, and a 390 px mobile layout
  without document overflow or JavaScript errors.

Five sessions from the final test produced ten video files. Their manifest byte
counts matched actual disk sizes; all had WebM container headers, correct unique
session folders and no leftover `.part` files after finalization. A partial
camera-disconnection session was explicitly distinguished from complete sessions.
Private logs, screenshots and synthetic recordings remain under `.runtime/` and
are excluded from the branch.

## Limits

No Windows host or physical USB cameras were connected to this verification.
The batch launcher, Windows Explorer integration, actual device drivers, USB bus
bandwidth and multi-encoder performance need a smoke test on the target Windows
computer. The UI supports up to 16 selected cameras; this is a contract limit,
not a validated hardware capacity. No hardware frame synchronization is claimed.
