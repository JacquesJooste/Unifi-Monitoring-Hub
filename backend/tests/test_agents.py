import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

from app.llm.agent import run_agent, seed_agents
from app.llm.anthropic_provider import AnthropicProvider
from app.llm.openai_provider import OpenAICompatibleProvider
from app.llm.tools import HubTools
from app.models import Agent, AlarmEvent, Connection, Site
from app.security import encrypt
from app.unifi.client import UnifiClient
from app.unifi.sync import sync_connection
from app.webhooks import map_payload

from .fixtures import SITE_KEY, transport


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
    assert health["latest"]["total_devices"] == 12 and health["site"]["name"] == "Head office"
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


def test_unconfigured_provider_fails_cleanly(session, monkeypatch):
    seed_agents(session, "anthropic")
    agent = session.query(Agent).first()
    start, end = window()
    run = run_agent(session, agent, window_start=start, window_end=end, provider_name="nope")
    assert run.status == "failed" and "unknown provider" in run.error
