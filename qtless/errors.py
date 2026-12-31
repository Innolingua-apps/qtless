"""One shape for the mistakes a caller can fix, and one line to report them.

`HintedError` is what the recipe, suite, search and evaluation modules raise: where the mistake is
(a JSON path), what it is, and how to fix it; a subclass sets the `code` a tool reports it under.
A tool answers with the line `format_error` builds, "[code] message" then "Next: step", and
`parse_error` reads such a line back apart.
"""


class HintedError(ValueError):
    """A mistake with where it is (a JSON path, "" for the whole), what it is and how to fix it.
    Subclasses set `code`; one with a usual fix sets `hint` as the default."""

    code = "invalid_request"
    hint = ""

    def __init__(self, path: str, message: str, hint: str | None = None):
        super().__init__(f"{path}: {message}" if path else message)
        self.path, self.message = path, message
        if hint is not None:
            self.hint = hint


def format_error(code: str, message: str, hint: str) -> str:
    """The error line a tool returns: '[code] message' then 'Next: hint'."""
    return f"[{code}] {message}\nNext: {hint}"


def parse_error(text: str) -> tuple[str, str, str]:
    """A `format_error` line read back as (code, message, hint). A first line without a
    '[code] ' prefix is the whole message with code ""; without a 'Next: ' line the hint is ""."""
    first, _, hint = text.partition("\nNext: ")
    if first.startswith("["):
        code, sep, message = first[1:].partition("] ")
        if sep:
            return code, message, hint
    return "", first, hint


class NotFound(KeyError, ValueError):
    """Something a caller named is not in the store: a `kind` ("run", "project", "conversation",
    "search run", "decision", "circuit") and its `id`. It is a KeyError and a ValueError, so code
    that caught either keeps working; a tool reports it as `<kind>_not_found`."""

    def __init__(self, kind: str, id, message: str | None = None):
        super().__init__(message or f"no {kind} {id!r}")
        self.kind, self.id = kind, id

    def __str__(self) -> str:
        return str(self.args[0])

    @property
    def code(self) -> str:
        return self.kind.replace(" ", "_") + "_not_found"
