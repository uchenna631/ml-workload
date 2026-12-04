# These tests run FastAPI in process and simulate Ollama responses. They do not
# require a running server, model, or Kubernetes cluster.
import asyncio
import json

import httpx
import pytest

from app.main import MODEL, app, get_ollama_client


def request(method, path, **kwargs):
    # ASGITransport does not run startup/shutdown itself. Enter lifespan explicitly
    # so tests create and close the shared backend client as production does.
    async def send():
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://test",
            ) as client:
                return await client.request(method, path, **kwargs)

    # Keep tests synchronous while executing the application's async handlers.
    return asyncio.run(send())


def test_liveness():
    # Liveness reports that the gateway process can serve HTTP requests.
    response = request("GET", "/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "alive"}

@pytest.fixture
def mock_ollama():
    # Override only the outbound Ollama client. Requests still exercise real
    # FastAPI routing, validation, and HTTPX request/response handling.
    def configure(handler):
        async def override_client():
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(handler),
                base_url="http://ollama",
            ) as client:
                yield client

        app.dependency_overrides[get_ollama_client] = override_client

    yield configure
    # FastAPI overrides are shared application state; remove ours after each test.
    app.dependency_overrides.pop(get_ollama_client, None)


@pytest.fixture
def forbidden_backend(mock_ollama):
    # Fail immediately if validation or liveness unexpectedly triggers inference.
    def backend(req):
        pytest.fail(f"Unexpected backend request: {req.method} {req.url}")

    mock_ollama(backend)

@pytest.mark.parametrize("model_available", [True, False])
def test_readiness_checks_model(mock_ollama, model_available):
    # A reachable Ollama server is insufficient: the configured model must exist.
    def backend(req):
        assert req.method == "GET"
        assert req.url.path == "/api/tags"

        models = [{"name": MODEL}] if model_available else []
        return httpx.Response(200, json={"models": models})

    mock_ollama(backend)

    response = request("GET", "/health/ready")

    if model_available:
        assert response.status_code == 200
        assert response.json() == {"status": "ready"}
    else:
        assert response.status_code == 503
        assert response.json()["detail"] == "Model not available"


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"prompt": ""},
        {"prompt": "x" * 4001},
        {"prompt": None},
        {"prompt": True},
        {"prompt": 123},
        {"prompt": 1.5},
        {"prompt": []},
        {"prompt": {}},
        [],
        "Hello",
    ],
)
def test_generate_rejects_invalid_prompts(payload, forbidden_backend):
    # Cover missing, empty, oversized, and incorrectly typed inputs. The fixture
    # also proves that rejected requests never call the inference backend.
    response = request("POST", "/generate", json=payload)

    assert response.status_code == 422

def test_generate_success(mock_ollama):
    # Check both contracts: the native Ollama request and the public gateway reply.
    def backend(req):
        assert req.method == "POST"
        assert req.url.path == "/api/generate"
        assert json.loads(req.content) == {
            "model": MODEL,
            "prompt": "Hello",
            "stream": False,
        }
        return httpx.Response(
            200,
            json={"response": "Hello back"},
        )

    mock_ollama(backend)

    response = request(
        "POST", "/generate", json={"prompt": "Hello"}
    )

    assert response.status_code == 200
    assert response.json() == {"answer": "Hello back"}


@pytest.mark.parametrize(
    ("method", "path", "failure_status", "timeout_status"),
    [
        ("GET", "/health/ready", 503, 503),
        ("POST", "/generate", 502, 504),
    ],
)
@pytest.mark.parametrize(
    "failure",
    [
        "connection", "timeout", "http_error", "connect_timeout",
        "write_timeout", "pool_timeout", "read_error", "protocol_error",
    ],
)
def test_backend_failures(
    mock_ollama,
    method,
    path,
    failure_status,
    timeout_status,
    failure,
):
    # Run each failure against both endpoints. Readiness always returns 503;
    # generation distinguishes timeout (504) from other backend failures (502).
    def backend(req):
        # Raising an HTTPX exception tests error mapping, not actual timeout timing
        # or connection-pool exhaustion. The HTTP-error case returns a real 500.
        exceptions = {
            "connection": httpx.ConnectError,
            "timeout": httpx.ReadTimeout,
            "connect_timeout": httpx.ConnectTimeout,
            "write_timeout": httpx.WriteTimeout,
            "pool_timeout": httpx.PoolTimeout,
            "read_error": httpx.ReadError,
            "protocol_error": httpx.RemoteProtocolError,
        }
        if failure in exceptions:
            raise exceptions[failure]("Private backend diagnostic", request=req)
        return httpx.Response(
            500,
            json={"error": "Internal backend failure"},
        )

    mock_ollama(backend)

    kwargs = (
        {"json": {"prompt": "Hello"}}
        if method == "POST"
        else {}
    )
    response = request(method, path, **kwargs)

    expected = (
        timeout_status
        if "timeout" in failure
        else failure_status
    )
    assert response.status_code == expected
    detail = (
        "Ollama unavailable" if method == "GET"
        else "Inference backend timed out" if "timeout" in failure
        else "Inference backend failure"
    )
    # Internal exception messages must not leak into the public response.
    assert response.json() == {"detail": detail}


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"response": None},
        {"response": 123},
        {"response": False},
        {"response": []},
        {"response": {}},
        None,
        [],
        "answer",
        42,
        False,
    ]
)
def test_invalid_response(mock_ollama, payload):
    # Valid JSON can still violate the backend contract: we require an object
    # containing a string-valued "response".
    def backend(req):
        return httpx.Response(
            200,
            # Encode explicitly so Python None becomes literal JSON null;
            # HTTPX's json=None argument would instead produce an empty body.
            content=json.dumps(payload).encode(),
        )
    mock_ollama(backend)

    
    response = request(
        "POST", "/generate", json={"prompt": "Hello"}
    )

    assert response.status_code == 502
    assert response.json() == {
        "detail": "Invalid inference backend response"}

@pytest.mark.parametrize("body", [b"not json", b"", b'{"response":', b"\xff"])
def test_invalid_json(mock_ollama, body):
    # Exercise non-JSON text, an empty body, truncated JSON, and invalid encoding.
    def backend(req):
        return httpx.Response(
            200,
            content=body,
        )
    mock_ollama(backend)

    response = request(
            "POST", "/generate", json={"prompt": "Hello"}
        )

    assert response.status_code == 502
    assert response.json() == {"detail": "Invalid inference backend response"}

@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"[]",
        b"{}",
        b'{"models": null}',
        b'{"models": {}}',
        b'{"models": [{}]}',
        b'{"models": [{"name": null}]}',
        b"",
        b"\xff",
        b"null",
        b"false",
        b'{"models": "invalid"}',
        b'{"models": [null]}',
        b'{"models": ["invalid"]}',
        b'{"models": [{"name": 42}]}',
        b'{"models": [{"name": false}]}',
    ],
)
def test_readiness_rejects_malformed_backend_response(
    mock_ollama, body
):
    # HTTP 200 must not mark the gateway ready when the model listing is unusable.
    # Cover parsing errors, wrong top-level types, and malformed model entries.
    def backend(req):
        return httpx.Response(
            200,
            content=body,
            headers={"Content-Type": "application/json"},
        )

    mock_ollama(backend)

    response = request("GET", "/health/ready")

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Invalid inference backend response"
    }


@pytest.mark.parametrize("prompt", ["x", "x" * 4000, "\U0001f680" * 4000, "Hello\n\"world\""])
def test_generate_accepts_boundaries_and_preserves_text(mock_ollama, prompt):
    # Both length limits are inclusive. Unicode length is measured in characters,
    # not encoded bytes; quotes and newlines must survive the JSON round trip.
    def backend(req):
        assert json.loads(req.content)["prompt"] == prompt
        return httpx.Response(200, json={"response": prompt})

    mock_ollama(backend)
    response = request("POST", "/generate", json={"prompt": prompt})
    assert response.status_code == 200
    assert response.json() == {"answer": prompt}


@pytest.mark.parametrize("answer", ["", "\u4f60\u597d \U0001f680\nnext line"])
def test_generate_preserves_valid_backend_text(mock_ollama, answer):
    # Empty output is valid under the current string contract. Preserve Unicode
    # and newlines, and expose only "answer", without Ollama's extra metadata.
    mock_ollama(lambda req: httpx.Response(
        200, json={"response": answer, "done": True, "eval_count": 3}
    ))
    response = request("POST", "/generate", json={"prompt": "Hello"})
    assert response.status_code == 200
    assert response.json() == {"answer": answer}


@pytest.mark.parametrize("body", [b"", b'{"prompt":', b"null", b"123"])
def test_generate_rejects_invalid_request_body(body, forbidden_backend):
    # Reject absent/truncated JSON and JSON values that are not request objects.
    response = request(
        "POST", "/generate", content=body,
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422


@pytest.mark.parametrize("status", [301, 401, 404, 429, 503])
@pytest.mark.parametrize("method,path,expected", [
    ("GET", "/health/ready", 503),
    ("POST", "/generate", 502),
])
def test_backend_http_errors_are_sanitized(mock_ollama, status, method, path, expected):
    # Backend redirects and client/server errors become stable gateway errors.
    # A Location header lets us detect accidental redirect following as well.
    calls = []

    def backend(req):
        calls.append(req)
        return httpx.Response(
            status, content=b"Private backend diagnostic",
            headers={"Location": "http://unexpected.example/"},
        )

    mock_ollama(backend)
    kwargs = {"json": {"prompt": "Hello"}} if method == "POST" else {}
    response = request(method, path, **kwargs)
    assert response.status_code == expected
    assert response.json() == {"detail": (
        "Ollama unavailable" if method == "GET" else "Inference backend failure"
    )}
    assert len(calls) == 1  # No redirects or implicit inference retries.


@pytest.mark.parametrize("method,path,expected", [
    ("GET", "/health/ready", 503),
    ("POST", "/generate", 502),
])
def test_backend_empty_success_is_invalid(mock_ollama, method, path, expected):
    # A 204 is successful HTTP, but neither endpoint can use it without JSON data.
    mock_ollama(lambda req: httpx.Response(204))
    kwargs = {"json": {"prompt": "Hello"}} if method == "POST" else {}
    response = request(method, path, **kwargs)
    assert response.status_code == expected
    assert response.json() == {"detail": "Invalid inference backend response"}


@pytest.mark.parametrize("names,expected", [
    (["other:latest", MODEL], 200),
    ([MODEL, MODEL], 200),
    (["qwen2.5:latest"], 503),
])
def test_readiness_requires_exact_model_tag(mock_ollama, names, expected):
    # Find the target among other models, tolerate duplicate entries, and reject
    # another tag of the same model family.
    mock_ollama(lambda req: httpx.Response(
        200, json={"models": [{"name": name} for name in names]}
    ))
    response = request("GET", "/health/ready")
    assert response.status_code == expected
    assert response.json() == (
        {"status": "ready"} if expected == 200
        else {"detail": "Model not available"}
    )


def test_liveness_never_calls_backend(forbidden_backend):
    # Backend outages must not cause Kubernetes to restart a healthy gateway.
    response = request("GET", "/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


@pytest.mark.parametrize("abnormal_shutdown", [False, True])
def test_lifespan_closes_backend_client(abnormal_shutdown):
    # Release client resources on normal exit and when an exception unwinds
    # lifespan. This verifies cleanup without opening backend connections.
    async def exercise():
        backend = None

        async def run():
            nonlocal backend
            async with app.router.lifespan_context(app):
                backend = app.state.ollama_client
                assert not backend.is_closed
                if abnormal_shutdown:
                    raise RuntimeError("Simulated application failure")

        if abnormal_shutdown:
            with pytest.raises(RuntimeError, match="Simulated application failure"):
                await run()
        else:
            await run()
        assert backend.is_closed

    asyncio.run(exercise())


def test_concurrent_generations_keep_responses_separate(mock_ollama):
    # Interleave requests in one application lifespan and check that each caller
    # receives its own result. This is a correctness check, not a load test.
    async def backend(req):
        prompt = json.loads(req.content)["prompt"]
        await asyncio.sleep(0)  # Let other requests execute before responding.
        return httpx.Response(200, json={"response": f"Answer: {prompt}"})

    mock_ollama(backend)

    async def exercise():
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                responses = await asyncio.gather(*[
                    client.post("/generate", json={"prompt": str(i)})
                    for i in range(8)
                ])
        for i, response in enumerate(responses):
            assert response.status_code == 200
            assert response.json() == {"answer": f"Answer: {i}"}

    asyncio.run(exercise())
