# VEKTALE Brain loopback API reference

The API is an opt-in, trusted-local-user interface. Start it from an installed environment:

```text
vektale-brain serve --root brain-output --port 8765
```

The CLI prints a fresh bearer token. Keep it private. The server binds to `127.0.0.1`; it is not an Internet service and must not be reverse-proxied or exposed to an untrusted network.

## Authentication and restrictions

Every route requires `Authorization: Bearer <token>`. The token must be at least 32 ASCII characters. Requests with a non-loopback Host header or any `Origin` header are refused. JSON POST bodies are limited to 65,536 bytes. The active queue is bounded. The caller cannot provide filesystem output roots or model paths. These controls do not make the API a hardened multi-tenant service.

Identity is a stable local metadata/prompt policy and is available without network access or model initialization. It is not a lookup table of canned question/answer pairs.

## Routes

### `GET /v1/capabilities`

Returns runtime availability and declared feature/provenance metadata.

### `GET /v1/identity`

Returns the authenticated first-party VEKTALE Brain identity metadata, including version, developer, Feather foundation, and architecture. The CLI equivalent is `vektale-brain identity`; the Python SDK exposes `Brain(...).identity()` and `capabilities()["identity"]`.

### `POST /v1/jobs`

Submit a generation request with `Content-Type: application/json`:

```json
{
  "prompt": "Explain how a seed grows",
  "model": "feather-0.5b",
  "duration": 4,
  "render": true,
  "connected": false,
  "memes": false
}
```

Accepted request fields are `prompt` (required), `model`, `duration`, `render`, `synthesize_narration`, `memes`, `connected`, and `voice`. See the Python SDK documentation for validation constraints. A successful submission returns HTTP 202 and `{ "id": "<32 lowercase hex>", "status": "queued" }`. Queue saturation returns HTTP 429. Invalid JSON/fields return HTTP 400; unsupported content type/transfer encoding returns HTTP 415.

### `GET /v1/jobs/{id}`

Returns queued/running/succeeded/failed status for a job retained in in-memory API history. A failed job returns a generic error and does not expose stack traces or paths. A missing/expired job returns HTTP 404. Successful jobs write artifacts beneath the server operator's configured `--root`; the API does not return an MP4 download URL.

## Example polling

```text
curl -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"prompt":"Explain how a seed grows","duration":4,"render":true}' \
  http://127.0.0.1:8765/v1/jobs
```

Use the returned id with `GET /v1/jobs/{id}` until terminal status. Protect the token, prompt, local output and persistent experience data. Connected research/media flags can contact third-party services.
