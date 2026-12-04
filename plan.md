# AI inference platform implementation plan

Last updated: 4 December 2026 (Europe/London).

## Objective and working agreement

Build a production-oriented inference lab using Kubernetes, Ollama
(`qwen2.5:0.5b`), a FastAPI gateway, persistent storage, network isolation,
Prometheus, and Grafana. Prepare a separate path to AWS EKS GPU inference with
vLLM.

Work one stage at a time: explain the design, let the learner implement and test,
review the evidence, then proceed. Update this file after verified progress or a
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
  Production-image verification remains pending. The validation command emitted
  a non-fatal pip cache warning; set `PIP_CACHE_DIR=/tmp/pip-cache` in future
  non-root verification containers to give pip a writable cache location.
- Docker is reachable (verified 4 December). At the last Kubernetes check on
  25 November, context `docker-desktop` pointed to `https://127.0.0.1:51085`,
  which refused connections. Kubernetes connectivity has not been rechecked today.
- At the previous inspection, Docker node containers were running. The control-plane container had a configured
  host-port binding but no active published API port was reported. The cause has
  not been established; current workload and PVC health cannot be verified.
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
- [ ] Record runtime verification that the container UID is non-zero.

Acceptance: image builds, starts as non-root, and `/health/live` returns HTTP 200.

## Stage 2 — Gateway resilience and automated tests (in progress)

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
- [ ] Record the regeneration/installation workflow and enable explicit hash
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

## Stage 3 — Reproducible Kubernetes deployment

- [x] Define one Ollama replica with a Recreate strategy, PVC, and internal Service.
- [x] Define two gateway replicas using Ollama's internal Service.
- [x] Define resource requests/limits and gateway liveness/readiness probes.
- [ ] Restore Kubernetes API connectivity without resetting the cluster or
  deleting persistent data.
- [ ] Reinspect nodes, Deployments, Pods, Services, endpoints, PVC, and storage.
- [ ] Add a namespace manifest for `ai-platform`.
- [ ] Pin Ollama's image and give each gateway build a distinct deployable version.
- [ ] Document loading or publishing gateway images for the local cluster.
- [ ] Add Ollama startup, liveness, and readiness probes.
- [ ] Implement explicit, repeatable model provisioning and verify completion.
- [ ] Build and deploy the latest tested gateway code.
- [ ] Verify both gateway replicas become ready and a real generation succeeds.
- [ ] Verify the model remains available after replacing the Ollama Pod.

Acceptance: a documented deployment sequence produces working inference, two
ready gateway replicas, and persistent model storage. One Ollama replica remains
a backend availability limit; a PVC alone does not provide high availability.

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

1. Clean Python 3.12 verification is complete. Learner enables hash checking in
   the production Dockerfile, builds a distinct gateway image, verifies its
   non-root UID and liveness, and records the dependency regeneration workflow. Future lock
   regeneration must retain Docker environment argument
   `-e PIP_TOOLS_CACHE_DIR=/tmp/pip-tools-cache` for a writable compiler cache.
2. Learner checks Docker Desktop Kubernetes status and restarts Docker Desktop if
   needed, avoiding a Kubernetes reset. Then verify:

   ```bash
   kubectl --context docker-desktop --request-timeout=10s get nodes
   kubectl --context docker-desktop --request-timeout=10s \
     -n ai-platform get deployments,pods,services,pvc
   ```

3. Review results, update this checkpoint, and begin the remaining deployment
   prerequisites and Ollama probes.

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
