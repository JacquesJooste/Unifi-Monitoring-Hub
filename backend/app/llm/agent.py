"""Agent definitions and runs."""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Agent, AgentRun, Site, utcnow
from .base import LLMProvider
from .providers import get_provider
from .tools import TOOL_NAMES, HubTools

SITE_SUMMARISER_PROMPT = """You are a senior network operations analyst reviewing a UniFi deployment for a managed-services team.

Use the tools to gather evidence before writing: site health and trends, alarm statistics, the most important individual alarms, device inventory and ISP/WAN quality for the requested site and time window. Base every statement on tool data and say plainly when data is missing (for example, no ISP metrics or no alarms received).

Write the summary in Markdown with these sections:
1. **Overall status**: one line rating (Healthy / Needs attention / Critical) and why.
2. **Key events**: the alarms and changes that matter, with times and devices.
3. **Connectivity**: WAN uptime, latency, packet loss and outages.
4. **Devices**: offline devices, firmware updates pending, anything unusual.
5. **Recommendations**: up to five concrete, prioritised actions.

Keep it concise and practical. Times are UTC unless the site's timezone is given."""

DEFAULT_AGENTS = [
    {
        "name": "Site summariser",
        "description": "Summarises a site's health, alarms, devices and ISP quality over a time window, with recommendations.",
        "system_prompt": SITE_SUMMARISER_PROMPT,
        "tools": TOOL_NAMES,
    }
]


def seed_agents(session: Session, provider: str) -> None:
    for spec in DEFAULT_AGENTS:
        if not session.scalars(select(Agent).where(Agent.name == spec["name"])).first():
            session.add(Agent(provider=provider, model=None, **spec))
    session.commit()


def run_agent(
    session: Session,
    agent: Agent,
    *,
    window_start: datetime,
    window_end: datetime,
    site_id: str | None = None,
    prompt: str | None = None,
    provider_name: str | None = None,
    model: str | None = None,
    provider: LLMProvider | None = None,
    run: AgentRun | None = None,
    chat: bool = False,
) -> AgentRun:
    """Run ``agent`` and record the result. Pass ``run`` to fill in a row queued by the API."""
    run = run or AgentRun(agent_id=agent.id)
    try:
        provider = provider or get_provider(provider_name or agent.provider)
    except Exception as exc:
        run.provider, run.status, run.error, run.finished_at = provider_name or agent.provider, "failed", str(exc), utcnow()
        run.prompt = run.prompt or prompt or ""
        session.add(run)
        session.commit()
        return run
    model = model or agent.model
    site = session.get(Site, site_id) if site_id else None
    if prompt is None:
        target = f"site '{site.name}' (site_id {site.id}, timezone {site.timezone or 'unknown'})" if site else "all monitored sites"
        prompt = (
            f"Summarise {target} for the window {window_start.isoformat()} to {window_end.isoformat()} (UTC)."
        )

    run.provider, run.model, run.site_id = provider.name, model, site_id
    run.window_start, run.window_end, run.prompt, run.status = window_start, window_end, prompt, "running"
    session.add(run)
    session.commit()

    tools = HubTools(session, window_start, window_end, site_id).specs(agent.tools or None)
    try:
        system = agent.system_prompt
        if chat:
            system += "\n\nFor this conversation, answer the user's questions directly rather than writing a new structured summary. Use tools when needed."
        result = provider.run(system=system, prompt=prompt, tools=tools, model=model)
        run.output = result.text
        run.model = result.model or model
        run.tool_calls = [asdict(c) for c in result.tool_calls]
        run.status = "succeeded" if result.stop_reason not in ("refusal", "max_steps") else result.stop_reason
    except Exception as exc:
        run.status = "failed"
        run.error = f"{type(exc).__name__}: {exc}"[:2000]
    run.finished_at = utcnow()
    session.commit()
    return run
