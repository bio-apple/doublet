"""Errors the question path can recover from."""


class OptionalModelUnavailable(RuntimeError):
    """An optional local model is not installed or failed to load."""


class IndexMismatch(RuntimeError):
    """The on-disk index does not match the paragraphs just written."""
