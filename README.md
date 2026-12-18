# POSTURE · Local USB video recorder

The `Grabacion` branch isolates the multi-camera recorder from the POSTURE
dashboard. Run a small local Python server, open the web interface, select USB
cameras and save one video per camera. No Docker, database, GPU, Node.js, pip
packages, pose estimation or metric computation is required.

The complete processing/dashboard module remains on `Server-Dashboard`.
The interface is in Spanish; project documentation is in English.

## Start on Windows

1. Install **Python 3.10 or newer**, including the Python launcher or PATH option.
2. Clone this branch, or download its source ZIP and extract it:

   ```powershell
   git clone --branch Grabacion --single-branch https://github.com/3dperceptionlab/Posture.git
   cd Posture
   ```

3. Double-click **`start_windows.bat`**. Keep the console window open.
4. Open **http://localhost:8765** in **Chrome or Edge** on the same Windows PC as
   the USB cameras. The launcher opens the default browser automatically; copy
   the address into Chrome/Edge if a different browser is configured.

Nothing needs to be installed in a Python environment. You can also use an
existing environment and run:

```powershell
python recorder.py
```

To choose another local destination, including a path containing spaces:

```powershell
py -3 recorder.py --output "D:\POSTURE recordings"
```

Other options:

```powershell
py -3 recorder.py --port 8766 --no-browser
```

`start_windows.bat` forwards the same arguments. On Linux/macOS, use
`python3 recorder.py` or `./start.sh`.

## Record

1. Connect the cameras. Press **Detectar cámaras** and grant camera permission.
   Windows camera privacy settings must allow desktop applications/browser use.
2. Select a different USB source in each camera card. **Añadir cámara** adds
   another view; devices containing `webcam` in their label are preferred.
   The interface supports 1–16 cameras; practical capacity depends on USB
   controllers, bandwidth, CPU and browser encoder resources.
3. Enter a session name, optional operator identifier and optional table height.
4. Set the requested resolution/FPS and press **Abrir cámaras**. Each preview
   reports the resolution/rate actually negotiated by the device.
5. Press **Grabar todas**. All recorder start commands run in the same browser
   event-loop turn. The red recording indicator and elapsed clock confirm capture.
6. Press **Detener y guardar**. All stop commands are issued before waiting for
   uploads. Wait for **Grabación guardada** before closing the page or Python.

There is **no audio**. Captured streams are encoded directly with MediaRecorder;
no overlays, resizing, inference or transcoding are applied by the server.
The preferred format is **WebM/VP8**, with browser-supported WebM/VP9 or MP4
fallbacks. Installing FFmpeg is not necessary. A `.webm` file is a regular video
that can later be imported into the full POSTURE vision laboratory. MP4 is not
forced, and a filename extension is never changed to simulate conversion.

**USB cameras are not hardware synchronized.** Start/stop command offsets are
saved in milliseconds in the manifest; these are command timings, not exposure
times or proof of frame alignment. Video timestamps remain those produced by
the browser's encoder. Actual frame rates can vary during recording.

## Local folder hierarchy

Default destination: `recordings/` beside `recorder.py`, independent of the
terminal's starting directory. An example session is:

```text
recordings/
  2026-12-18/
    p-operator-01/
      10-30-15-123_p-piece-finishing_a1b2c3d4/
        session.json
        camera-01_p-front.webm
        camera-02_p-side.webm
```

Date and time in folder names use the recording PC's local timezone. The JSON
contains UTC creation/start/end dates, operator, table height, camera labels,
requested container, actual initial device settings, byte counts, durations,
command timing offsets and any errors. User-provided names are converted to
Windows-safe folder/file components; the original labels stay in JSON. Repeated
names create distinct sessions and do not overwrite existing recordings.

**Grabaciones guardadas** lists the latest 200 sessions, with per-camera video
playback/download and the session metadata. On Windows, **Abrir carpeta** opens
that session in Explorer. Files are independent of this list and can be copied
directly from the destination directory. There is no automatic deletion.

The local Python process writes the files on its own computer. Open the page on
that same PC. The server binds to `127.0.0.1`; `localhost` provides the browser's
secure context for USB camera access without certificates. Serving it on an
ordinary remote HTTP hostname will not provide that camera context.

## Interrupted saves

Videos stream to disk in small blocks while recording. A `*.webm.part` (or
`*.mp4.part`) file is renamed to its final filename only after its byte count
is verified during finalization. Retried blocks are checked against previously
written bytes to avoid duplicate content.

If the connection or disk write fails, capture stops for all cameras. Keep the
page open, resolve the issue and press **Reintentar guardado**. Unsent chunks
remain in browser memory until a successful retry; reloading the page loses
those unsent chunks. A growing upload backlog also stops capture to limit memory
use. No browser application can preserve unsent data after a forced browser exit.

Disconnecting a camera stops the group and records a partial session rather
than silently dropping that view. On a Python restart, unfinished sessions are
marked **Interrumpida**, and existing `.part` files remain on disk. Such truncated
files may need external container repair and are not presented as complete
videos. Completed sessions and originals are never removed by recovery.

## Verification

Storage and HTTP tests use only the Python standard library:

```powershell
py -3 -m unittest discover -s tests -v
```

See [verification notes](docs/VERIFICATION.md) for software checks and hardware
limits. The local API is documented in [docs/API.md](docs/API.md).

Recordings, temporary files, local environments and `.env` files are ignored by
Git. With a custom `--output` directory inside the checkout, keep it under
`recordings/` or `data/`, or add that directory to `.gitignore` before committing.
Do not run two recorder processes against the same output directory.

## Funding

POSTURE receives support through an ARISE open call. ARISE is co-funded by the
European Union's Horizon Europe programme, grant agreement **101135784**. The EU
funding acknowledgement is retained in the recorder footer. Asset provenance is
in [static/branding/README.md](static/branding/README.md).
