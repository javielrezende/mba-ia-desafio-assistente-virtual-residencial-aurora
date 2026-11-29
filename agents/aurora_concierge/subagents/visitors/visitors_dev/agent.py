"""Standalone clone for testing the `visitors` specialist in adk web."""

from agents.aurora_concierge.subagents.visitors.agent import visitors_subagent

root_agent = visitors_subagent.clone(update={"mode": "chat"})
