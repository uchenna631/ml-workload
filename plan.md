# AI inference platform implementation plan

Last updated: 4 December 2026 (Europe/London).

## Objective and working agreement

Build a production-oriented inference lab using Kubernetes, Ollama
(`qwen2.5:0.5b`), a FastAPI gateway, persistent storage, network isolation,
Prometheus, and Grafana. Prepare a separate path to AWS EKS GPU inference with
vLLM.

Work one stage at a time: explain the design, implement required file changes
directly (as requested on 4 December), verify them, and let the learner review
and test each stage before proceeding. Update this file after verified progress or a
change in scope. Mark tasks complete only when their acceptance criteria have
been met; distinguish repository configuration from observed deployment state.

## Current checkpoint

- Latest verified test runs (4 December): **91 passed** in the host Python 3.10
  virtualenv and **91 passed** in a fresh Python 3.12 container.
- Generation validates backend JSON and response structure; malformed-response
  tests cover invalid JSON, a missing response, and a null response.
- Readiness validates model-list structure; all seven malformed-response cases
  are implemented and passing.
- Dependency input files and both generated Python 3.12 lock files now exist.
  Installation from the development lock passed `--require-hashes` in a clean
  Python 3.12 container, and `pip check` reported no broken requirements.
  The production Dockerfile now enforces `--require-hashes`; image
  `ai-gateway:stage2` built successfully, runs as UID/GID 1000, and passed
  `pip check`. Its live HTTP probe returned 200, and readiness returned 503 with
  `Ollama unavailable`, as expected outside Kubernetes. The temporary probe
  container was removed after verification. The earlier test command emitted
  a non-fatal pip cache warning; set `PIP_CACHE_DIR=/tmp/pip-cache` in future
  non-root verification containers to give pip a writable cache location.
- Docker and Kubernetes are reachable (verified 4 December). The configured
  API endpoint `https://127.0.0.1:51085` works again and both nodes are Ready.
  No cluster reset or API endpoint change was needed in this turn.
- Applied the namespace manifest and digest-pinned Ollama deployment with HTTP
  startup, liveness, and readiness probes. Rollout completed successfully: one
  Ready Ollama replica with zero restarts and two Ready gateway replicas.
- The 5 GiB PVC remains Bound to the same volume; `qwen2.5:0.5b` remained installed
  after Ollama Pod replacement. A real request through the deployed gateway
  returned HTTP 200 and `{"answer": "2"}`.
- The live gateway still runs `ai-gateway:v1`, not the newly tested `stage2`
  image. Deployment of the current gateway code remains pending.
- Historical inspection on 17 November found two ready gateway replicas, one
  ready Ollama replica, a bound 5 GiB PVC, and the model installed. Prometheus and
  Grafana also existed. These observations are not evidence of current health or
  of the latest gateway code being deployed.
- The README retains the original baseline; this file tracks current progress.

## Stage 1 — Repository and container baseline

- [x] Move gateway code into `app/` and manifests into `k8s/`.
- [x] Update Dockerfile to launch `uvicorn app.main:app`.
- [x] Add `.dockerignore` for Git data, virtualenvs, and Python caches.
- [x] Receive successful container liveness check from the learner.
- [x] Configure the container to run as a non-root user.
- [x] Record runtime verification that the container UID is non-zero: UID/GID
  1000 in image `ai-gateway:stage2` on 4 December.

Acceptance: image builds, starts as non-root, and `/health/live` returns HTTP 200.

## Stage 2 — Gateway resilience and automated tests (complete)

- [x] Implement `/generate`, `/health/live`, and `/health/ready`.
- [x] Configure backend URL and model through environment variables.
- [x] Reuse an HTTPX client through FastAPI lifespan and dependency injection.
- [x] Separate production and development dependency declarations.
- [x] Use HTTPX ASGITransport and MockTransport for offline tests.
- [x] Test prompt validation, successful inference, model-aware readiness,
  connection failures, upstream HTTP errors, and timeouts.
- [x] Return 502 for inference backend failures and 504 for inference timeouts.
- [x] Validate malformed generation responses and test the three recorded cases.
- [x] Validate readiness model-list structure and return 503 for invalid responses.
- [x] Add seven malformed-readiness response cases: invalid JSON, top-level list,
  missing `models`, null `models`, object-valued `models`, model without `name`,
  and model with null `name`.
- [x] Verify the expanded suite: **23 passed** on 3 December.
- [x] Generate pinned, hashed runtime and development dependency locks under
  Python 3.12; development resolution is constrained by the runtime lock.
- [x] Record the regeneration/installation workflow and enable explicit hash
  checking in the production Dockerfile.
- [x] Validate the gateway under the container's Python 3.12 runtime: hash-verified
  installation, clean dependency compatibility check, and 91 passing tests.
- [x] Expand meaningful edge-case coverage without changing application behaviour.

Verified coverage: request length boundaries and Unicode preservation; missing
and incorrectly typed prompts; malformed/empty request JSON; successful and
empty-string generated text; invalid JSON, encoding, and backend schemas;
exact-tag model selection and multiple/duplicate models; connection, protocol,
read, and timeout variants; upstream redirects and 4xx/5xx status mapping;
sanitized error bodies; no backend calls on rejected requests or liveness;
client cleanup on normal/exceptional lifespan exit; concurrent response isolation.

These tests use in-process ASGI and mocked backend transport. They do not prove
actual timeout timing, connection-pool exhaustion, sustained-load behaviour,
Kubernetes isolation, model persistence, or live inference. Whitespace-only
prompts and extra request fields retain the current application policy.

Repeat the Python 3.12 checks from the repository root:

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -e PIP_CACHE_DIR=/tmp/pip-cache \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  python:3.12-slim sh -ec '
    python -m venv /tmp/testenv
    /tmp/testenv/bin/python -m pip install \
      --no-cache-dir --require-hashes -r requirements-dev.txt
    /tmp/testenv/bin/python -m pip check
    /tmp/testenv/bin/python -m pytest -q -p no:cacheprovider
  '
```

Acceptance: offline tests verify API contracts and expected backend failure
responses; the production image can be rebuilt reproducibly.

Dependency workflow: edit the `.in` files, regenerate both `.txt` files under
Python 3.12, review the changes, and rerun the clean-container checks above.
Commit both inputs and generated locks. Keep development dependencies constrained
to the runtime lock. Do not manually edit the generated lock files.

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  -e PIP_TOOLS_CACHE_DIR=/tmp/pip-tools-cache \
  -v "$PWD:/workspace" \
  -w /workspace \
  python:3.12-slim sh -ec '
    python -m venv /tmp/lockenv
    /tmp/lockenv/bin/python -m pip install --no-cache-dir pip-tools==7.7.0
    /tmp/lockenv/bin/pip-compile --generate-hashes \
      --output-file=requirements.txt requirements.in
    /tmp/lockenv/bin/pip-compile --generate-hashes \
      --output-file=requirements-dev.txt requirements-dev.in
  '
```

Production image verification:

```bash
docker build -t ai-gateway:stage2 .
docker run --rm ai-gateway:stage2 id
docker run --rm -e PIP_CACHE_DIR=/tmp/pip-cache \
  ai-gateway:stage2 python -m pip check
```

Application dependencies are locked; `python:3.12-slim` remains a mutable base
image tag, so this does not establish byte-for-byte image reproducibility.

## Stage 3 — Reproducible Kubernetes deployment

- [x] Define one Ollama replica with a Recreate strategy, PVC, and internal Service.
- [x] Define two gateway replicas using Ollama's internal Service.
- [x] Define resource requests/limits and gateway liveness/readiness probes.
- [x] Verify Kubernetes API connectivity is restored without resetting the
  cluster or deleting persistent data.
- [x] Reinspect nodes, Deployments, Pods, Services, endpoints, PVC, and storage.
- [x] Add and apply a namespace manifest for `ai-platform`.
- [x] Pin Ollama to the currently running image digest (Ollama 0.40.21).
- [ ] Deploy the distinct tested gateway version instead of the live `v1` image.
- [ ] Document loading or publishing gateway images for the local cluster.
- [x] Add and deploy Ollama startup, liveness, and readiness probes; verify rollout.
- [ ] Implement explicit, repeatable model provisioning and verify completion.
- [ ] Build and deploy the latest tested gateway code.
- [x] Verify both existing gateway replicas are ready and real generation succeeds.
- [ ] Repeat readiness/inference verification after deploying the current gateway.
- [x] Verify the model remains available after replacing the Ollama Pod.

Acceptance: a documented deployment sequence produces working inference, two
ready gateway replicas, and persistent model storage. One Ollama replica remains
a backend availability limit; a PVC alone does not provide high availability.

Ollama probe design: startup and liveness use `/api/version`; readiness uses
`/api/tags`. Startup allows approximately five minutes (60 attempts at five-second
intervals) before restart, and gates the other probes. Readiness tests server
availability so provisioning can reach the Service even before the model is
installed. The gateway's readiness separately checks for `qwen2.5:0.5b`; probes
do not run generation or load the model. See
[Kubernetes probe semantics](https://kubernetes.io/docs/concepts/workloads/pods/probes/).

The deployment retains `Recreate` and the existing PVC. Its probe/image update
briefly removed Ollama availability; both gateways correctly reported unready
and then recovered. This is expected with a single inference backend.

Validation performed: server-side dry run, review of `kubectl diff`, rollout
completion, Ready Pod status, unchanged bound volume, `ollama list`, and real
gateway inference. The image was already cached on the worker node; no new
Ollama version or model was downloaded.

## Stage 4 — Network isolation and workload hardening

- [ ] Inspect the network implementation and establish policy enforcement.
- [ ] Add namespace-scoped default-deny ingress and egress policies.
- [ ] Allow intended gateway ingress, gateway-to-Ollama traffic, DNS, monitoring,
  and the model-provisioning traffic actually required.
- [ ] Test both allowed and denied connections; policy creation alone is
  insufficient evidence of isolation.
- [ ] Add appropriate security contexts, capability restrictions, and service
  account token settings; verify writable storage requirements.

Acceptance: intended requests succeed, unauthorized paths fail, and hardened
containers start and operate correctly.

## Stage 5 — Prometheus and Grafana

- [ ] Inspect existing monitoring resources before choosing an integration.
- [ ] Expose HTTP and backend request counts, latency, and failures.
- [ ] Use bounded metric labels; exclude prompts and generated text.
- [ ] Version scrape configuration, Grafana dashboards, and useful alerts under
  `monitoring/`.
- [ ] Verify scrape health and demonstrate a real request in metrics and Grafana.
- [ ] Exercise a backend failure and verify the relevant monitoring signal.

Acceptance: monitoring distinguishes gateway traffic, latency, and backend
failures, with repeatable configuration in the repository.

## Stage 6 — AWS EKS GPU and vLLM preparation

- [ ] Separate the gateway's public contract from inference backend adapters.
- [ ] Plan and test an adapter for vLLM's OpenAI-compatible API; Ollama's native
  request/response format cannot be reused unchanged.
- [ ] Verify model and artifact compatibility with the chosen vLLM deployment.
- [ ] Document GPU node capacity, drivers/device support, scheduling, resource
  requests, model storage/cache, image distribution, and IAM.
- [ ] Prepare separate cloud configuration and cost controls.
- [ ] Document rollout, health checks, and operational validation.

Acceptance: a reviewed, technically concrete migration path. Cloud deployment is
outside this preparation stage and requires a separate user instruction.

## Immediate next steps

1. Review the Ollama probe/image changes and successful rollout/persistence checks.
2. Implement repeatable model provisioning without tying server readiness to
   model presence; verify that an already installed model is handled safely.
3. Document and use local-cluster image loading, update the gateway manifest to
   the tested version, deploy, and rerun readiness and real inference checks.
4. Update this checkpoint before proceeding to network isolation.

## Progress log

| Date | Verified progress or finding |
| --- | --- |
| 17 November 2026 | Inspected repository and live baseline; recorded initial staged plan. |
| 24 November 2026 | Reconciled work from another thread: 16 tests pass; malformed generation handling and readiness validation exist. Kubernetes API connection refused; current deployments unverified. |
| 24 November 2026 | Created this living plan; readiness validation tests and cluster connectivity are the next checkpoints. |
| 25 November 2026 | Rechecked: 16 tests pass; seven malformed-readiness cases are still absent. Kubernetes API still refuses connections. Next exercise focuses on the offline readiness tests, which do not require cluster access. |
| 3 December 2026 | Verified all 23 tests pass, including seven malformed-readiness cases. Docker reachable. Next exercise: dependency locks and clean Python 3.12 verification; Kubernetes status not rechecked today. |
| 4 December 2026 | Learner reported compiler PermissionError at `/.cache`. Confirmed input files exist and a non-root Python 3.12 container can write under `/tmp`. Corrected compiler command to use an explicit writable cache; awaiting retry. |
| 4 December 2026 | Inspected generated Python 3.12 runtime/development lock files: exact versions and hashes are present. Next checkpoint: clean hash-verified installation, dependency compatibility check, and 23 tests under Python 3.12. |
| 4 December 2026 | Expanded gateway suite to 91 cases; all pass on host Python 3.10 and in a clean Python 3.12 container. Development-lock installation passed hash checking and `pip check`. No application changes needed. Coverage and limits recorded; production-image verification is next. |
| 4 December 2026 | Added explanatory comments to test helpers, fixtures, and each test group. Confirmed the parsed test code is unchanged; the existing 91-case verification still applies. |
| 4 December 2026 | User requested direct implementation of required file changes. Updated Dockerfile to enforce hashes and documented the dependency workflow. Built `ai-gateway:stage2`; verified UID/GID 1000, clean `pip check`, liveness 200, and expected standalone readiness 503. Removed the temporary container. Kubernetes deployments were not changed. |
| 4 December 2026 | Kubernetes reachable again; both nodes Ready. Added/applied namespace manifest and Ollama HTTP probes, pinning the existing 0.40.21 image by digest. Server dry run and rollout passed. Model survived Pod replacement on the same bound PVC; both existing gateway replicas Ready and live inference returned 200/answer 2. Gateway still runs older `v1`; tested-image deployment and model provisioning remain pending. |
