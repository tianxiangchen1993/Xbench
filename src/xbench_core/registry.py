"""Open enumerations: enum-like string constants that plugins can extend.

``Technique`` and ``DataKind`` used to be ``StrEnum``s, which made adding XPS
or UV-vis an edit to core.  An :class:`OpenEnum` keeps every behaviour the rest
of the code relies on — ``DataKind.GR``, ``DataKind("gr")``, ``.value``,
iteration in registration order, ``case DataKind()`` patterns, and equality
and hashing as the plain string — while letting a plugin call
:meth:`OpenEnum.register` at runtime.

Members are ``str`` subclasses, so a kind that has been through Qt or JSON and
come back as ``"gr"`` still compares and hashes equal to ``DataKind.GR``.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, ClassVar, Self

__all__ = ["OpenEnum", "RegistrationError"]


class RegistrationError(ValueError):
    """A member was registered twice with conflicting definitions."""


class _OpenEnumMeta(type):
    """Class-level behaviour: lookup by value, iteration, membership, ``len``."""

    def __call__(cls, value: Any) -> Any:
        # ``DataKind("gr")`` looks up, exactly like an Enum; it never creates.
        if isinstance(value, cls):
            return value
        try:
            return cls._members[str(value)]
        except KeyError:
            raise ValueError(f"{value!r} is not a registered {cls.__name__}") from None

    def __iter__(cls) -> Iterator[Any]:
        return iter(tuple(cls._members.values()))

    def __len__(cls) -> int:
        return len(cls._members)

    def __contains__(cls, value: object) -> bool:
        return str(value) in cls._members

    def __getitem__(cls, name: str) -> Any:
        """``DataKind["GR"]`` — lookup by *name*, as ``Enum.__getitem__`` does."""
        for member in cls._members.values():
            if member.name == name:
                return member
        raise KeyError(name)


class OpenEnum(str, metaclass=_OpenEnumMeta):
    """Base class.  Each subclass keeps its own member table."""

    _members: ClassVar[dict[str, Any]]
    name: str

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        cls._members = {}

    @classmethod
    def register(cls, name: str, value: str) -> Self:
        """Add a member, reachable as ``cls.<name>`` and ``cls(value)``.

        Registering the same ``(name, value)`` again returns the existing
        member, so a plugin that is loaded twice is harmless.  Reusing a name
        or a value for something *different* is refused: two plugins silently
        sharing ``"abs"`` would merge their files into one kind.
        """
        if not name.isidentifier():
            raise RegistrationError(f"{cls.__name__} name {name!r} is not an identifier")
        existing = cls._members.get(value)
        if existing is not None:
            if existing.name == name:
                return existing
            raise RegistrationError(
                f"{cls.__name__} value {value!r} is already registered as {existing.name}"
            )
        clash = cls.__dict__.get(name)
        if clash is not None:
            raise RegistrationError(
                f"{cls.__name__}.{name} is already registered as {str(clash)!r}"
            )
        member = str.__new__(cls, value)
        member.name = name
        cls._members[value] = member
        setattr(cls, name, member)
        return member

    @classmethod
    def unregister(cls, value: str) -> None:
        """Remove a member.  For tests that register throw-away plugins."""
        member = cls._members.pop(str(value))
        delattr(cls, member.name)

    @property
    def value(self) -> str:
        return str.__str__(self)

    def __str__(self) -> str:
        return str.__str__(self)

    def __repr__(self) -> str:
        return f"<{type(self).__name__}.{self.name}: {self.value!r}>"

    def __reduce__(self) -> tuple[Any, tuple[str]]:
        # Unpickling goes through the lookup, so identity (``is``) survives.
        return (type(self), (self.value,))

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: dict[int, Any]) -> Self:
        return self
