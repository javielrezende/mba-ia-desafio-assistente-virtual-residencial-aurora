"""Standalone clone for testing the `reservations` specialist in adk web."""

from agents.aurora_concierge.subagents.reservations.agent import reservations_subagent

root_agent = reservations_subagent.clone(update={"mode": "chat"})
