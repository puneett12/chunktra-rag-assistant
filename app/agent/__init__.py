"""The renewal agent.

LangChain ships with LangSmith, a hosted tracing service that starts sending
prompts and documents out as soon as an environment variable turns it on.
Everything here stays on this machine, so it is switched off for good, before
any LangChain code is imported.
"""

import os

for _name in ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2"):
    os.environ[_name] = "false"
