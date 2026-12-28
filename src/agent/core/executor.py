"""Tool registration and runtime validation for local LLM agent calls."""

import json
import time
from dataclasses import dataclass
from typing import Callable


@dataclass(repr=False)
class ToolCallContext:
    """Metadata the LLM sees and the executor uses to validate a tool call."""

    name: str
    function_pointer: Callable
    expected_arguments: dict[str, type]
    description: str
    example_usage: dict | None = None
    expected_return_type: type | None = None

    # Expose only the tool metadata needed inside the agent prompt.
    def ToLlmContext(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "arguments": {
                key: value.__name__
                for key, value in self.expected_arguments.items()
            },
            "example_usage": self.example_usage,
            "expected_return_type": (
                self.expected_return_type.__name__
                if self.expected_return_type
                else None
            ),
        }

    def __repr__(self):
        return json.dumps(self.ToLlmContext(), indent=2)


class ToolExecutor:
    """Dispatch named tool calls after validating arguments and return shape."""

    def __init__(self, name: str):
        self.name = name
        self.call_contexts: dict[str, ToolCallContext] = {}

    # Add a callable to the registry under the name the LLM will use.
    def RegisterTool(self, tool_context: ToolCallContext) -> None:
        self.call_contexts[tool_context.name] = tool_context
        print(f"{self.name} registered tool: {tool_context.name}")

    # Return prompt-safe descriptions of every registered tool.
    def GetRegisteredTools(self):
        return [tool_context.ToLlmContext() for tool_context in self.call_contexts.values()]

    # Validate, execute, and normalize one LLM-requested tool call.
    def HandleCallRequest(self, call_name: str, arguments: dict) -> dict:
        if call_name not in self.call_contexts:
            return {"execution_success": False, "error": f"Unknown tool: {call_name}"}

        tool_context = self.call_contexts[call_name]
        expected_arguments = tool_context.expected_arguments

        if set(arguments.keys()) != set(expected_arguments.keys()):
            return {
                "execution_success": False,
                "tool_used": call_name,
                "error": "Mismatched arguments",
                "expected": list(expected_arguments.keys()),
                "received": list(arguments.keys()),
            }

        for argument_name, argument_type in expected_arguments.items():
            if not isinstance(arguments[argument_name], argument_type):
                return {
                    "execution_success": False,
                    "tool_used": call_name,
                    "error": "Mismatched argument types",
                    "argument": argument_name,
                    "expected": argument_type.__name__,
                    "received": type(arguments[argument_name]).__name__,
                }

        execution_begin = time.perf_counter()
        try:
            tool_result = tool_context.function_pointer(**arguments)
            execution_time_ms = (time.perf_counter() - execution_begin) * 1000

            if (
                not isinstance(tool_result, dict)
                or "execution_success" not in tool_result
                or "result" not in tool_result
                or "metadata" not in tool_result
            ):
                return {
                    "execution_success": False,
                    "tool_used": call_name,
                    "error": "Tool did not return a valid result dictionary",
                    "execution_time_ms": execution_time_ms,
                }

            if not tool_result["execution_success"]:
                return {
                    "execution_success": False,
                    "tool_used": call_name,
                    "error": tool_result.get("error", "Tool failed to execute"),
                    "metadata": tool_result.get("metadata", {}),
                    "execution_time_ms": execution_time_ms,
                }

            if (
                tool_context.expected_return_type is not None
                and not isinstance(tool_result.get("result"), tool_context.expected_return_type)
            ):
                return {
                    "execution_success": False,
                    "tool_used": call_name,
                    "error": "Mismatched return type",
                    "expected": tool_context.expected_return_type.__name__,
                    "received": type(tool_result.get("result")).__name__,
                    "execution_time_ms": execution_time_ms,
                }

            return {
                "execution_success": True,
                "tool_used": call_name,
                "result": tool_result.get("result", None),
                "metadata": tool_result.get("metadata", {}),
                "execution_time_ms": execution_time_ms,
            }
        except Exception as error:
            execution_time_ms = (time.perf_counter() - execution_begin) * 1000
            return {
                "execution_success": False,
                "tool_used": call_name,
                "error": f"Tool execution failed: {str(error)}",
                "execution_time_ms": execution_time_ms,
            }
