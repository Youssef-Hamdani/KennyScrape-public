"""Abstract LLM interface expected by AgentRunner."""

from abc import ABC, abstractmethod


class LLM(ABC):
    """Base class for chat backends that accept OpenAI-style message lists."""

    # Return the raw assistant content for the supplied chat messages.
    @abstractmethod
    def Chat(self, messages):
        pass
