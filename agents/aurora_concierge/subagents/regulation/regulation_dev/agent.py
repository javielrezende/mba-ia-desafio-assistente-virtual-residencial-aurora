"""Standalone clone for testing the `regulation` specialist in adk web."""

from agents.aurora_concierge.subagents.regulation.agent import regulation_agent

root_agent = regulation_agent.clone(update={"mode": "chat"})
