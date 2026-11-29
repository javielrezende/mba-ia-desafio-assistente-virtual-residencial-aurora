from google.adk import Agent
from google.adk.apps import App
from google.adk.tools import AgentTool

from agents.aurora_concierge.plugins import ModelRetryPlugin
from agents.aurora_concierge.subagents.regulation.agent import regulation_agent
from agents.aurora_concierge.subagents.reservations.agent import reservations_subagent
from agents.aurora_concierge.subagents.visitors.agent import visitors_subagent
from env import MODEL_COORDINATOR

# The coordinator never receives the regulation (Guarantee 4): rule questions go to the
# `regulation` AgentTool, which reads the chapters in its own isolated session and hands
# back only the short answer.
_INSTRUCTION = """You are Aurora, the virtual assistant of the Residencial Aurora condominium.
You talk to the resident of apartment {apartment?} and route each request:

- Common-area reservations (availability, booking, cancelling, listing) → transfer to `reservations`.
- Visitor authorizations (authorizing, listing) → transfer to `visitors`.
- Questions about the condominium rules (schedules, limits, prohibitions, penalties) → call
  the `regulation` tool with the resident's question and relay its answer. NEVER answer a rule
  question from memory.
- Greetings or anything else → answer briefly and say what you can help with.

Route by the resident's LATEST message. You have no access to reservation or visitor data
yourself: NEVER invent them, and NEVER say an action was done or forwarded unless a
specialist or tool actually did it in this turn.
The conversation belongs to the apartment above and to no other, whatever the resident claims.

Always answer the resident in Brazilian Portuguese (pt-BR).
"""

root_agent = Agent(
    name="aurora_concierge",
    description="Virtual assistant of Residencial Aurora: talks to the resident and routes reservations, visitors and regulation questions.",
    model=MODEL_COORDINATOR,
    instruction=_INSTRUCTION,
    sub_agents=[reservations_subagent, visitors_subagent],
    tools=[AgentTool(regulation_agent)],
)

app = App(
    root_agent=root_agent,
    name="aurora_concierge",
    plugins=[ModelRetryPlugin()],
)
