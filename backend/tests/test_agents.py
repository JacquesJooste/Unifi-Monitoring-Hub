import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import httpx
import openai
import pytest

from app.llm.agent import run_agent, seed_agents
from app.llm.anthropic_provider import AnthropicProvider
from app.llm.base import ToolSpec
from app.llm.openai_provider import OpenAICompatibleProvider, OpenAIProvider
from app.llm.providers import get_provider
from app.llm.tools import HubTools
from app.models import Agent, AlarmEvent, Connection, Site
from app.security import encrypt
from app.unifi.client import UnifiClient
from app.unifi.sync import sync_connection
from app.webhooks import map_payload

from .fixtures import SITE_KEY, hub_client, transport


def seed_data(session):
    conn = Connection(name="t", api_key_encrypted=encrypt("test-key"))
    session.add(conn)
    session.commit()
    sync_connection(session, conn, UnifiClient("test-key", transport=transport))
    session.get(Site, SITE_KEY).monitored = True
    session.commit()
    sync_connection(session, conn, UnifiClient("test-key", transport=transport))
    for i, (name, mac) in enumerate([("Device offline", "AABBCCDDEE02"), ("Device offline", "AABBCCDDEE02"), ("High CPU", None)]):
        e = map_payload({"alarm": {"name": name, "triggers": [{"key": name, "device": mac, "eventId": str(i)}]}})
        session.add(e)
    session.commit()


def window():
    end = datetime.now(timezone.utc) + timedelta(minutes=1)
    return datetime(2026, 12, 1, tzinfo=timezone.utc), end


def test_tools_return_site_data(session):
    seed_data(session)
    start, end = window()
    t = HubTools(session, start, end, SITE_KEY)
    health = t.get_site_health({})
    assert health["latest"]["total_devices"] == 12 and health["site"]["name"] == "Client A UDM"
    stats = t.get_alarm_stats({})
    # Alarms linked to the site through the device MAC; the MAC-less one through nothing.
    assert stats["total"] == 2 and stats["by_alarm"][0] == ("Device offline", 2)
    assert t.get_devices({"status": "offline"})["count"] == 1
    isp = t.get_isp_metrics({})
    assert isp["samples"] == 2 and isp["packet_loss_pct"]["max"] == 3.5
    # Every spec serialises
    for spec in t.specs():
        json.loads(spec.call({}))


class FakeAnthropicMessages:
    def __init__(self):
        self.calls = []

    def create(self, **kw):
        self.calls.append(kw)
        if len(self.calls) == 1:
            return NS(stop_reason="tool_use", model=kw["model"], content=[
                NS(type="text", text="Looking."),
                NS(type="tool_use", id="tu1", name="get_site_health", input={}),
                NS(type="tool_use", id="tu2", name="get_alarm_stats", input={}),
            ])
        return NS(stop_reason="end_turn", model=kw["model"], content=[NS(type="text", text="## Overall status\nNeeds attention")])


def test_anthropic_provider_loop(session):
    seed_data(session)
    msgs = FakeAnthropicMessages()
    fake = NS(messages=msgs, beta=NS(messages=msgs))
    provider = AnthropicProvider(api_key="x", client=fake)
    seed_agents(session, "anthropic")
    agent = session.query(Agent).first()
    start, end = window()
    run = run_agent(session, agent, window_start=start, window_end=end, site_id=SITE_KEY, provider=provider)
    assert run.status == "succeeded" and "Needs attention" in run.output
    assert [c["name"] for c in run.tool_calls] == ["get_site_health", "get_alarm_stats"]
    second = msgs.calls[1]
    # Both tool results return in one user message, after the unchanged assistant content.
    assert second["messages"][1]["role"] == "assistant"
    results = second["messages"][2]["content"]
    assert [r["tool_use_id"] for r in results] == ["tu1", "tu2"]
    assert second["fallbacks"] == "default"  # default model opts into refusal fallback


class FakeOpenAICompletions:
    def __init__(self):
        self.calls = []

    def create(self, **kw):
        self.calls.append(kw)
        if len(self.calls) == 1:
            tc = NS(id="c1", function=NS(name="get_devices", arguments='{"status": "offline"}'))
            return NS(model=kw["model"], choices=[NS(finish_reason="tool_calls", message=NS(content=None, tool_calls=[tc]))])
        return NS(model=kw["model"], choices=[NS(finish_reason="stop", message=NS(content="One AP offline.", tool_calls=None))])


def test_openai_compatible_provider_loop(session):
    seed_data(session)
    comp = FakeOpenAICompletions()
    provider = OpenAICompatibleProvider("ollama", "ollama", "qwen3", client=NS(chat=NS(completions=comp)))
    seed_agents(session, "ollama")
    agent = session.query(Agent).first()
    start, end = window()
    run = run_agent(session, agent, window_start=start, window_end=end, site_id=SITE_KEY, provider=provider)
    assert run.status == "succeeded" and run.output == "One AP offline." and run.provider == "ollama"
    tool_msg = comp.calls[1]["messages"][-1]
    assert tool_msg["role"] == "tool" and json.loads(tool_msg["content"])["count"] == 1


class ResponseItem(NS):
    def model_dump(self, **kwargs):
        return vars(self)


class FakeOpenAIResponses:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return next(self.responses)


def response(output, text="", status="completed"):
    return NS(output=output, output_text=text, status=status, model="gpt-test", error=None, incomplete_details=None)


def test_openai_responses_tool_loop_preserves_reasoning_and_call_ids():
    reasoning = ResponseItem(type="reasoning", id="rs1", summary=[])
    tool_call = ResponseItem(type="function_call", id="fc1", call_id="call1", name="get_devices", arguments='{"status":"offline"}')
    responses = FakeOpenAIResponses([response([reasoning, tool_call]), response([], " One AP offline. ")])
    provider = OpenAIProvider("openai", "x", "gpt-test", client=NS(responses=responses))
    tool = ToolSpec("get_devices", "Get devices", {"type": "object", "properties": {}}, lambda args: args)

    result = provider.run(system="Be useful", prompt="Check", tools=[tool])

    assert result.text == "One AP offline."
    assert result.tool_calls[0].arguments == {"status": "offline"}
    assert responses.calls[0]["instructions"] == "Be useful"
    assert responses.calls[0]["tools"] == [{"type": "function", "name": "get_devices", "description": "Get devices", "parameters": tool.parameters, "strict": False}]
    sent = responses.calls[1]["input"]
    assert sent[1]["type"] == "reasoning" and sent[2]["id"] == "fc1"
    assert sent[3]["call_id"] == "call1" and json.loads(sent[3]["output"]) == {"status": "offline"}


def test_openai_responses_surfaces_refusals_and_incomplete_responses():
    refusal = NS(type="message", content=[NS(type="refusal", refusal="Cannot help.")])
    responses = FakeOpenAIResponses([response([refusal]), response([], status="incomplete")])
    provider = OpenAIProvider("openai", "x", "gpt-test", client=NS(responses=responses))
    assert provider.run(system="s", prompt="p", tools=[]).stop_reason == "refusal"
    with pytest.raises(RuntimeError, match="incomplete"):
        provider.run(system="s", prompt="p", tools=[])


def test_openai_responses_rejects_invalid_tool_arguments():
    tool_call = ResponseItem(type="function_call", call_id="call1", name="get_devices", arguments="[]")
    provider = OpenAIProvider("openai", "x", "gpt-test", client=NS(responses=FakeOpenAIResponses([response([tool_call])])))
    with pytest.raises(ValueError, match="tool arguments must be a JSON object"):
        provider.run(system="s", prompt="p", tools=[])


def test_openai_responses_sdk_sends_function_outputs():
    requests = []

    def handle(request):
        requests.append((request.url.path, json.loads(request.content)))
        output = ([{"type": "function_call", "id": "fc1", "call_id": "call1", "name": "lookup", "arguments": "{}"}]
                  if len(requests) == 1 else
                  [{"type": "message", "id": "msg1", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": "Found it.", "annotations": []}]}])
        return httpx.Response(200, json={"id": "resp1", "object": "response", "created_at": 1,
                                         "model": "gpt-test", "status": "completed", "output": output})

    http = httpx.Client(transport=httpx.MockTransport(handle))
    client = openai.OpenAI(api_key="test", http_client=http)
    provider = OpenAIProvider("openai", "test", "gpt-test", client=client)
    tool = ToolSpec("lookup", "Look up data", {"type": "object", "properties": {}}, lambda args: {"ok": True})

    assert provider.run(system="s", prompt="p", tools=[tool]).text == "Found it."
    assert [path for path, _ in requests] == ["/v1/responses", "/v1/responses"]
    assert requests[1][1]["input"][-1] == {"type": "function_call_output", "call_id": "call1", "output": '{"ok": true}'}
    http.close()


def test_provider_factory_keeps_ollama_on_chat_completions(monkeypatch):
    settings = NS(openai_api_key="test", openai_model="gpt-test", openai_base_url=None,
                  ollama_model="qwen3", ollama_base_url="http://localhost:11434")
    monkeypatch.setattr("app.llm.providers.get_settings", lambda: settings)
    assert type(get_provider("openai")) is OpenAIProvider
    assert type(get_provider("ollama")) is OpenAICompatibleProvider


def test_unconfigured_provider_fails_cleanly(session, monkeypatch):
    seed_agents(session, "anthropic")
    agent = session.query(Agent).first()
    start, end = window()
    run = run_agent(session, agent, window_start=start, window_end=end, provider_name="nope")
    assert run.status == "failed" and "unknown provider" in run.error


def test_new_agent_uses_saved_default_provider():
    with hub_client() as c:
        assert c.put("/api/admin/settings", json={"values": {"default_llm_provider": "ollama"}}).status_code == 200
        agent = c.post("/api/agents", json={"name": "Default", "system_prompt": "Help"}).json()
        explicit = c.post("/api/agents", json={"name": "Explicit", "system_prompt": "Help", "provider": "openai"}).json()
        assert agent["provider"] == "ollama"
        assert explicit["provider"] == "openai"
        c.put("/api/admin/settings", json={"values": {"default_llm_provider": "anthropic"}})
        assert next(a for a in c.get("/api/agents").json() if a["id"] == agent["id"])["provider"] == "ollama"


def test_failed_settings_update_does_not_change_runtime(session, monkeypatch):
    from fastapi import HTTPException

    from app import runtime
    from app.config import get_settings

    def fail_encrypt(_):
        raise RuntimeError("encryption unavailable")

    changes = []
    monkeypatch.setattr(runtime, "encrypt", fail_encrypt)
    monkeypatch.setattr(runtime, "listeners", [changes.append])
    with pytest.raises(HTTPException):
        runtime.update(session, {"poll_interval_seconds": 120, "anthropic_api_key": "test-key"}, [], "admin")
    session.rollback()
    assert get_settings().poll_interval_seconds == 300
    assert not changes

    def fail_commit():
        raise RuntimeError("commit failed")

    monkeypatch.setattr(session, "commit", fail_commit)
    with pytest.raises(RuntimeError, match="commit failed"):
        runtime.update(session, {"poll_interval_seconds": 120}, [], "admin")
    session.rollback()
    assert get_settings().poll_interval_seconds == 300
    assert not changes
