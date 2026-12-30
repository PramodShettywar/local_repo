"""The real Anthropic and OpenAI SDK clients, talking to a local stub server instead of the internet.
This checks our requests and how replies and errors are handled. It says nothing about a model's answers."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.agents.graph import LLMSql
from app.config import get_settings
from app.llm.client import LLM, LLMError

ANSWER = json.dumps({"sql": "SELECT 1", "explanation": "One."})


@pytest.fixture
def stub():
    class H(BaseHTTPRequestHandler):
        status, text, stop, seen = 200, ANSWER, None, []

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            H.seen.append((self.path, dict(self.headers), body))
            if "chat/completions" in self.path:
                out = {"id": "c", "object": "chat.completion", "created": 1, "model": "m", "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
                       "choices": [{"index": 0, "finish_reason": H.stop or "stop", "message": {"role": "assistant", "content": H.text}}]}
            else:
                out = {"id": "m", "type": "message", "role": "assistant", "model": "m", "stop_reason": H.stop or "end_turn", "stop_sequence": None, "content": [{"type": "text", "text": H.text}],
                       "usage": {"input_tokens": 11, "output_tokens": 7}}
            data = json.dumps(out if H.status == 200 else {"type": "error", "error": {"type": "x", "message": "secret detail"}}).encode()
            self.send_response(H.status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    H.seen = []
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    H.url = f"http://127.0.0.1:{srv.server_port}"
    yield H
    srv.shutdown()


@pytest.fixture(params=["anthropic", "openai"])
def llm(request, stub, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", stub.url)
    s = get_settings().model_copy(update={"llm_provider": request.param, "llm_model": "test-model", "anthropic_api_key": "test-key", "openai_api_key": "test-key", "openai_base_url": stub.url + "/v1", "llm_timeout_seconds": 5})
    client = LLM(settings=s)
    client.provider.client = client.provider.client.with_options(max_retries=0)
    return client


def test_request_and_reply(llm, stub):
    out, usage = llm.ask("generate_sql", "SYSTEM TEXT", "USER TEXT", LLMSql)
    assert out.sql == "SELECT 1" and (usage["input_tokens"], usage["output_tokens"]) == (11, 7)
    _, headers, body = stub.seen[0]
    sent = json.dumps(body)
    assert body["model"] == "test-model" and "SYSTEM TEXT" in sent and "USER TEXT" in sent and "explanation" in sent  # the schema travels too
    assert "test-key" in json.dumps(headers) and "test-key" not in sent


@pytest.mark.parametrize("status,words", [(401, "rejected"), (429, "rate limit"), (500, "HTTP 500")])
def test_errors_are_plain_and_leak_nothing(llm, stub, status, words):
    stub.status = status
    with pytest.raises(LLMError, match=words) as e:
        llm.ask("x", "s", "u", LLMSql)
    assert "secret detail" not in str(e.value) and "test-key" not in str(e.value)


def test_malformed_reply(llm, stub):
    stub.text = "not json"
    with pytest.raises(LLMError):
        llm.ask("x", "s", "u", LLMSql)


def test_unreachable(llm, stub):
    llm.provider.client = llm.provider.client.with_options(base_url="http://127.0.0.1:9", timeout=1)
    with pytest.raises(LLMError, match="could not be reached"):
        llm.ask("x", "s", "u", LLMSql)
