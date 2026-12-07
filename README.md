# Avatar Studio — FaceFusion / RunPod Serverless
A single-user MVP source project, not a deployed or GPU-tested service.

## Start the dashboard
1. Install Docker Desktop. Files are stored on the local `studio-data` volume (`/data/files`) and served by the API; no cloud bucket is needed. For local-only use leave `PUBLIC_BASE_URL` blank.
2. Copy `.env.example` to `.env`, fill RunPod values and a public tunnel URL for `PUBLIC_BASE_URL` if you want the worker to reach this server. Keep secrets outside Git. `LICENSE_APPROVAL=false` blocks processing until audit is complete.
3. `docker compose up --build` then open http://localhost:3200. Bound to loopback; no authentication or multi-tenant isolation. Never expose this MVP publicly without authentication, CSRF protections, quotas and hardened upload limits.

## Deploy worker
- Read LICENSE-AUDIT.md. Obtain audited verification models (YuNet and SFace ONNX) and put them on a private worker volume; configure their absolute paths with `YUNET_MODEL` and `SFACE_MODEL`. Audit all FaceFusion dependencies as well. No weights included.
- `docker build --platform linux/amd64 -t YOUR_REGISTRY/avatar-worker:0.1 ./worker`
- `docker push YOUR_REGISTRY/avatar-worker:0.1`
- Create a RunPod queue-based Serverless endpoint using that image, RTX 3090/A5000 or compatible CUDA GPU, flex workers 0 active / 1 max, 30 minute execution timeout, 5 second idle timeout. Configure `STORAGE_HOST` (exact hostname of signed URLs, no scheme), verification model paths, `LICENSE_APPROVAL=true` only after review. Configure private volume if needed. First invocation may download FaceFusion model assets; pre-cache audited weights in production.
- Copy endpoint ID and API key into local `.env`; restart compose. The worker only receives URLs served by this app (`/api/files/...`); it never gets filesystem access. Set `STORAGE_HOST` on the worker to the hostname of `PUBLIC_BASE_URL`. Do not expose logs or credentials.

## Connecting RunPod to local storage
The worker must reach this machine to download the input and upload results. Expose the API over HTTPS and use that hostname in two places:
1. Start a tunnel: `ngrok http 8000`. Set `PUBLIC_BASE_URL=https://<name>.ngrok-free.dev` in `.env` and restart the API. Free ngrok URLs change on restart; update both settings when they do.
2. On the RunPod endpoint set `STORAGE_HOST=<name>.ngrok-free.dev` (hostname only, no scheme) — the worker rejects any other host. Also set `LICENSE_APPROVAL=true` and the `YUNET_MODEL` / `SFACE_MODEL` paths after the license audit.
3. Only loopback ports are published locally; never share the tunnel URL or run this without authentication.

## Operation
Add an authorized fictional face, upload MP4/MOV/MKV/WEBM (500 MB, 5 minutes maximum), select enhancement, attest consent, submit. The application polls RunPod every three seconds. Progress/FPS are parsed from FaceFusion CLI progress and sent through the SDK; exact output formatting and whether status surfaces progress must be verified against deployed versions. Privacy scan has independent frame counts and FPS. Cost is an estimate from reported executionTime, not invoice data; excludes startup, idle and storage charges. Original and normalized preview are deleted after one hour from submission once terminal, or manually. Local database and files live on the `studio-data` volume. Outputs remain on disk until deleted manually.

## Privacy behavior
The worker rejects frames with zero/multiple detected faces or uncertain identity match, and never uploads a rejected output. Strict single-face workflow: cut away to separate product B-roll after processing. YuNet/SFace thresholds are provisional and can cause false rejects or miss leakage, especially reflections, profiles and small faces. Manually review all frames and metadata before posting. Voice, hair, tattoos and environment remain identifying. Before preview contains original identity; keep private. Audio is re-encoded to AAC during normalization, not voice-generated; variable FPS is normalized and displayed resolution checked. Odd dimensions or unusual codecs may fail rather than silently resize. No guarantee of perfect timing or anonymity.

## Validation / known gaps
Python syntax checks only; no Docker build, npm install, CUDA inference, live RunPod or R2 tests performed here. FaceFusion pinned to 3.4.0 for CLI compatibility, but installer/CUDA libraries and CLI flags require a real build and smoke test. Start with a 5-second 1080p clip; compare audio duration, dimensions, frame count, identity and product integrity. Test failure cases (no face, multiple faces, occluded face), deletion, cold start, job progress and billing. Configure storage lifecycle and license evidence before using real footage. The application is deliberately not production-ready: no auth, cancellation, persistent retry reconciliation for ambiguous submissions, or invoice integration.

References: https://docs.facefusion.io/usage/cli-commands/general ; https://docs.facefusion.io/introduction/licenses ; https://docs.runpod.io/serverless/overview ; https://github.com/runpod/runpod-python
