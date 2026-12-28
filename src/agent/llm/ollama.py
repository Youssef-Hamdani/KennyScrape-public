"""Ollama chat backend for local agent experiments."""

import ollama

from .llm import LLM


class OllamaLLM(LLM):
    """Thin wrapper that adapts ollama.chat to the AgentRunner interface."""

    def __init__(self, model):
        self.model = model

    # Send chat messages to the configured local Ollama model.
    def Chat(self, messages):
        response = ollama.chat(model=self.model, messages=messages)
        return response["message"]["content"]
