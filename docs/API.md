# Local recorder API

Base URL: `http://localhost:8765`. Python standard-library HTTP server; no
external services. JSON errors have `{"error":"message"}`. The server accepts
only its loopback Host names and same-origin requests. Mutating requests require
`X-Recorder-Token`, obtained from `GET /api/config`. This per-process token is
used internally by the UI and is not a user login. No cross-origin access is
enabled. The application is intended for a single local operator/browser tab.

| Method and route | Purpose |
| --- | --- |
| `GET /api/config` | Token, output directory, free space and camera limit |
| `GET /api/sessions` | Latest 200 retained manifests |
| `POST /api/sessions` | Create one recording and its camera file definitions |
| `GET /api/sessions/{id}` | Session manifest |
| `PUT /api/sessions/{id}/chunks/{camera_id}/{offset}` | Append binary video bytes at an exact byte offset; maximum 4 MiB |
| `POST /api/sessions/{id}/finish` | Verify final byte counts, save timings and finalize files |
| `GET /api/sessions/{id}/metadata` | Download `session.json` |
| `GET /api/sessions/{id}/cameras/{camera_id}/video` | Play finalized video, with HTTP byte ranges |
| `GET /api/sessions/{id}/cameras/{camera_id}/download` | Download finalized video |
| `POST /api/sessions/{id}/open-folder` | Open that session's folder in Windows Explorer |

Create example:

```json
{
  "name": "Piece finishing",
  "operator": "operator-01",
  "table_height_cm": 75,
  "cameras": [
    {"label":"Front", "device_label":"USB Webcam A", "mime_type":"video/webm;codecs=vp8", "settings":{"width":1920,"height":1080,"frameRate":25}},
    {"label":"Side", "device_label":"USB Webcam B", "mime_type":"video/webm;codecs=vp8", "settings":{"width":1920,"height":1080,"frameRate":25}}
  ]
}
```

Creation returns `201` with the full manifest, a random `session_id`, camera IDs
`camera-01`, `camera-02`, and a relative output path. `table_height_cm` is nullable
and accepts whole centimetres between 20 and 200. Camera count: 1–16. Original
user/device labels are stored in JSON; safe generated names are used on disk.

Upload bodies are raw container fragments, `Content-Type: application/octet-stream`
and `Content-Length`. A successful response contains the cumulative `bytes` and
`duplicate` boolean. Retrying an identical already-written block returns success;
different bytes or an offset gap return `409`. Storage errors return `507`.

Finish example (repeat the camera entry for every selected camera):

```json
{
  "started_at": "2026-12-18T09:30:15.123Z",
  "ended_at": "2026-12-18T09:30:25.123Z",
  "duration_s": 10,
  "stop_reason": "manual",
  "cameras": [
    {"camera_id":"camera-01", "bytes":123456, "error":null, "start_offset_ms":0.4, "stop_offset_ms":10000.3},
    {"camera_id":"camera-02", "bytes":124567, "error":null, "start_offset_ms":1.1, "stop_offset_ms":10001.0}
  ]
}
```

The manifest reports `completed` only if all expected files have bytes and no
camera errors. Otherwise it reports `partial`. Missing bytes return `409`, so
the UI can retry transfer before finalization. Repeating the exact finish request
is idempotent. Camera start/stop offsets use the same browser monotonic clock;
these do not synchronize independent camera exposures. `created_at` is the server
timestamp, while capture start/end dates are reported by the browser.

There are no ROS, profile, pose, metric, authentication-user or database endpoints
in this branch. Existing camera recordings can be imported later into the
`Server-Dashboard` module.
