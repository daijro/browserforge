"""The errors BrowserForge raises. The TypeScript library raises the same names."""


class BrowserForgeError(Exception):
    """Base class of every BrowserForge error."""


class DataError(BrowserForgeError):
    """The data release is missing, unreadable, or not in a format this version reads."""


class InvalidNode(BrowserForgeError, KeyError):
    """A condition or target names a node the data does not have."""

    def __str__(self) -> str:  # KeyError would repr() the message
        return str(self.args[0]) if self.args else ''


class InvalidConstraints(BrowserForgeError, ValueError):
    """A condition matches no value its node ever takes."""


class RestrictiveConstraints(BrowserForgeError, ValueError):
    """Each condition is possible on its own, but no device in the data meets them all."""
