"""Manual sandbox for exercising AgentRunner tool-call behavior."""

from AgentRunner import AgentRunner
from Executor import ToolCallContext, ToolExecutor
from llm.ollama import OllamaLLM
import random


def TestTool(name: str):
    return {
        "execution_success": True,
        "result": f"Hello {name}",
        "metadata": {},
    }


def AddNumbers(a: int, b: int):
    return {
        "execution_success": True,
        "result": a + b,
        "metadata": {},
    }


def MultiplyNumbers(a: int, b: int):
    return {
        "execution_success": True,
        "result": a * b,
        "metadata": {},
    }


def RandomNumber():
    return {
        "execution_success": True,
        "result": random.randint(1, 10),
        "metadata": {},
    }


tool_executor = ToolExecutor("test_executor")

tool_executor.RegisterTool(
    ToolCallContext(
        name="test_tool",
        function_pointer=TestTool,
        expected_arguments={"name": str},
        description="A test tool that greets the user by name.",
        example_usage={"name": "Alice"},
        expected_return_type=str,
    )
)

tool_executor.RegisterTool(
    ToolCallContext(
        name="add_numbers",
        function_pointer=AddNumbers,
        expected_arguments={"a": int, "b": int},
        description="Adds two integers together.",
        example_usage={"a": 2, "b": 3},
        expected_return_type=int,
    )
)

tool_executor.RegisterTool(
    ToolCallContext(
        name="multiply_numbers",
        function_pointer=MultiplyNumbers,
        expected_arguments={"a": int, "b": int},
        description="Multiplies two integers together.",
        example_usage={"a": 2, "b": 3},
        expected_return_type=int,
    )
)

tool_executor.RegisterTool(
    ToolCallContext(
        name="random_number",
        function_pointer=RandomNumber,
        expected_arguments={},
        description="Returns a random integer between 1 and 10.",
        example_usage={},
        expected_return_type=int,
    )
)

runner = AgentRunner(
    name="test_agent",
    llm=OllamaLLM(model="qwen3:8b"),
    tool_executor=tool_executor,
    max_steps=5,
)

result = runner.Run(
    {
        "task": (
            "Call random_number. After seeing the result, you must use multiply_numbers to multiply "
            "it by 3 if it is greater than 5, otherwise use multiply_numbers to multiply it by 2. "
            "Return only the final number."
        )
    }
)

print(result)
