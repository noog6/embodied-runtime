"""Minimal provider-neutral text cognition and tool-call contract."""

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from embodied_runtime.attachments import ImageAttachment


class CognitionError(RuntimeError):
    """A text cognition request could not be completed."""

    def __init__(self, message: str, *, category: str = "cognition_error") -> None:
        super().__init__(message)
        self.category = category


class CognitionUnavailableError(CognitionError):
    """The configured cognition backend is unavailable."""


@dataclass(frozen=True, slots=True)
class CognitionToolDefinition:
    """One explicitly offered function and its JSON Schema arguments."""

    name: str
    description: str
    parameters: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class CognitionToolCall:
    """One provider-requested invocation with untrusted JSON arguments."""

    name: str
    arguments: str


@dataclass(frozen=True, slots=True)
class CognitionToolResult:
    """Tool evidence and local control metadata, kept separate from provider input."""

    output: str
    # The runtime will present this evidence in its next independent decision.
    # Adapters may return empty stage text instead of requesting unused prose.
    runtime_will_follow_up: bool = False


CognitionToolExecutor = Callable[[CognitionToolCall], Awaitable[CognitionToolResult]]
InstructionsProvider = Callable[[], str]


class TextCognitionBackend(ABC):
    """One independent operator or runtime-generated text request and response."""

    identifier: str
    supports_image_input = False

    async def prepare(self) -> None:
        """Perform optional backend-specific preparation before runtime readiness."""
        return None

    @abstractmethod
    async def respond(
        self,
        message: str,
        *,
        instructions: str | None = None,
        tools: Sequence[CognitionToolDefinition] = (),
        tool_executor: CognitionToolExecutor | None = None,
        refreshed_instructions: InstructionsProvider | None = None,
        image_attachments: Sequence[ImageAttachment] = (),
    ) -> str:
        """Return the text response to one independent request."""
