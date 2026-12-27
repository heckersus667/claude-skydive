"""Screen drivers. Each one follows the Screen protocol in skydive.types.

A driver may also offer these optional methods, which the hub uses when they exist:
  probe(action) -> Target | None   what the action would hit, for the safety check
  do_approved(action)              the same action after the owner allowed it
  halt()                           stop what is running right now
"""


class ScreenError(Exception):
    """The screen could not do it. The message is shown to Claude and the owner, so it never holds typed text."""


class AskOwner(ScreenError):
    """The screen's own guard wants the owner to agree first. Nothing was done."""
