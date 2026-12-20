"""The seam between a prompt and a model's answer, replacing LangChain (ADR-0002,
ADR-0088)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Generic, Protocol, TypeAlias, TypeVar, runtime_checkable

from pydantic import BaseModel, ValidationError

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

#: One turn, in the shape both ollama and the OpenAI API take.
Message: TypeAlias = dict[str, str]

#: What a call is constrained to and read back as (ADR-0004).
SchemaT = TypeVar("SchemaT", bound=BaseModel)

_QUOTED = 200

#: Half of a UTF-16 pair, as ``json`` hands back a ``"\ud83c"`` a page cut mid-emoji:
#: no client can encode it as UTF-8, and each row counts that ``UnicodeError`` as a
#: server it could not reach.
_LONE_SURROGATE = re.compile("[\ud800-\udfff]")


class UnreadableAnswerError(ValueError):
    """The server answered with something other than the JSON asked for (ADR-0019).

    ``cut_off`` is the server's own word that it stopped at its length limit, so
    the answer was unfinished rather than wrong."""

    def __init__(self, message: str, *, cut_off: bool = False) -> None:
        super().__init__(message)
        self.cut_off = cut_off


@dataclass(frozen=True, slots=True)
class Usage:
    """What one answer took of the model's context, in tokens, as its server counted
    them: the prompt it read and the answer it wrote."""

    prompt: int
    answer: int

    @property
    def total(self) -> int:
        return self.prompt + self.answer


class Meter:
    """What a chat model's last answer took: its server's count, ``None`` where the
    server gave none, and whether it was a remembered answer that took nothing."""

    __slots__ = ("last", "reused")

    def __init__(self) -> None:
        self.last: Usage | None = None
        self.reused = False

    def read(self, usage: Usage | None, *, reused: bool = False) -> None:
        self.last = usage
        self.reused = reused


@runtime_checkable
class Metered(Protocol):
    """A chat model that says what its answers took."""

    meter: Meter


def meter_of(model: object) -> Meter | None:
    """``model``'s meter, or ``None`` for one that keeps none, as a stand-in may not."""
    return model.meter if isinstance(model, Metered) else None


def counted(prompt: object, answer: object) -> Usage | None:
    """A server's two counts as a :class:`Usage`, or ``None`` unless both are whole
    numbers: a server that left one out said nothing worth showing."""
    if isinstance(prompt, int) and isinstance(answer, int):
        return Usage(prompt, answer)
    return None


class ChatModel(Protocol):
    """What the pipeline needs of a model server, and nothing else."""

    def answer(self, messages: Sequence[Message], schema: type[SchemaT]) -> SchemaT:
        """Answer ``messages`` with an instance of ``schema``, and nothing else."""


@runtime_checkable
class Closable(Protocol):
    """Something holding a connection open."""

    def close(self) -> None:
        """Release it; called once, by whoever opened it."""


def release(held: object) -> None:
    if isinstance(held, Closable):
        held.close()


def first_line(exc: Exception) -> str:
    """A failure's first line, or its type where it says nothing."""
    said = str(exc).strip()
    return said.splitlines()[0] if said else type(exc).__name__


@dataclass(frozen=True, slots=True)
class Prompt:
    """A system instruction and a human turn, each with ``{name}`` holes in it."""

    system: str
    human: str

    def format_messages(self, **values: Any) -> list[Message]:
        """Both turns filled in, as text UTF-8 can carry: a lone surrogate is sent as
        the replacement character, which an undecodable byte on a page already is."""
        return [
            {"role": "system", "content": _sendable(self.system.format(**values))},
            {"role": "user", "content": _sendable(self.human.format(**values))},
        ]


@dataclass(frozen=True, slots=True)
class Chain(Generic[SchemaT]):
    """A prompt, the model that answers it, and the schema the answer is read as."""

    prompt: Prompt
    model: ChatModel
    schema: type[SchemaT]

    def invoke(self, payload: Mapping[str, Any]) -> SchemaT:
        return self.model.answer(self.prompt.format_messages(**payload), self.schema)


def _sendable(text: str) -> str:
    return _LONE_SURROGATE.sub("\ufffd", text)


def read_answer(content: str, schema: type[SchemaT], *, cut_off: bool = False) -> SchemaT:
    """Read a server's answer back as ``schema``, or say it could not be, and whether
    the server said it stopped at its length limit."""
    try:
        return schema.model_validate_json(content)
    except ValidationError as exc:
        said = content.strip() or "nothing at all"
        raise UnreadableAnswerError(
            f"Invalid JSON answer: {said[:_QUOTED]}", cut_off=cut_off
        ) from exc
