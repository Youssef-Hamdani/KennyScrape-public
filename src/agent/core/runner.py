"""Minimal JSON/tool-call agent runner used by triage and market workflows."""

import json
import time
from pathlib import Path


class AgentPromptBuilder:
    """Build the system prompt that teaches an LLM the local tool protocol."""

    def __init__(self, name, tools, prompt_context: str | None = None):
        self.name = name
        self.tools = tools
        self.prompt_context = prompt_context

    # Render registered tools and response schema into a prompt string.
    def CreateAgentPrompt(self):
        prompt_context_block = ""
        if self.prompt_context:
            prompt_context_block = f"\nROLE AND WORKFLOW CONTEXT:\n{self.prompt_context}\n"
        return f"""
You are an agent named {self.name}.
{prompt_context_block}

AVAILABLE TOOLS:
{json.dumps(self.tools.GetRegisteredTools(), indent=2)}

RESPONSE FORMAT:
Return ONLY valid JSON.

If you need tools:
{{
  "type": "tool_call",
  "plan": "short explanation",
  "tool_calls": [
    {{
      "tool_name": "tool_name",
      "arguments": {{}}
    }}
  ]
}}

If you are done:
{{
  "type": "final",
  "result": "final answer or structured data"
}}
"""


class AgentRunner:
    """Loop over LLM responses, execute requested tools, and log the run."""

    def __init__(self, name, llm, tool_executor, max_steps=5, prompt_context: str | None = None):
        self.name = name
        self.llm = llm
        self.tool_executor = tool_executor
        self.max_steps = max_steps
        self.prompt_context = prompt_context

    # Run the agent until a final JSON response or max-step exhaustion.
    def Run(self, context):
        system_prompt = AgentPromptBuilder(
            name=self.name,
            tools=self.tool_executor,
            prompt_context=self.prompt_context,
        ).CreateAgentPrompt()
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": "Current task/context:\n" + json.dumps(context, indent=2)},
        ]
        return_message = {"error": "Agent exceeded max steps"}

        for _ in range(self.max_steps):
            raw_response = self.llm.Chat(messages)
            parsed_response = json.loads(raw_response)
            messages.append({"role": "assistant", "content": raw_response})

            if parsed_response["type"] == "final":
                return_message = parsed_response["result"]
                break

            if parsed_response["type"] == "tool_call":
                tool_results = []
                for tool_call in parsed_response["tool_calls"]:
                    tool_result = self.tool_executor.HandleCallRequest(
                        tool_call["tool_name"],
                        tool_call["arguments"],
                    )
                    tool_results.append(tool_result)

                messages.append({"role": "user", "content": "Tool results:\n" + json.dumps(tool_results, indent=2)})

        log_path = Path(__file__).resolve().parents[1] / "logs" / "agent_run_log.json"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if log_path.exists():
            try:
                existing_logs = json.loads(log_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                existing_logs = []
        else:
            existing_logs = []

        log_entry = {
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "messages": messages,
            "final_result": return_message,
        }
        existing_logs.append(log_entry)
        log_path.write_text(json.dumps(existing_logs, indent=2), encoding="utf-8")

        return return_message
