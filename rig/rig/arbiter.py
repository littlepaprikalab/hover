"""Epoch arbiter: decides which node the drone obeys (docs/03, "Arbiter rule").

The plant keeps (current_epoch, owner). A command is accepted if its epoch is greater than
the current epoch (the sender becomes owner), or equal to it and the sender is the owner.
Everything else is rejected, and the sender learns the current epoch and owner from the
COMMAND_RESULT, which is how a stale primary finds out it must stand down.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from rig.protocol import CommandResultCode, Sender


@dataclass
class Arbiter:
    current_epoch: int = 0
    owner: Sender = Sender.RIG  # RIG means no owner yet
    results: Counter[CommandResultCode] = field(default_factory=Counter)

    def decide(self, sender: Sender, epoch: int, crashed: bool) -> CommandResultCode:
        if crashed:
            result = CommandResultCode.REJECTED_CRASHED
        elif epoch > self.current_epoch:
            self.current_epoch = epoch
            self.owner = sender
            result = CommandResultCode.ACCEPTED
        elif epoch == self.current_epoch and sender == self.owner:
            result = CommandResultCode.ACCEPTED
        elif epoch == self.current_epoch:
            result = CommandResultCode.REJECTED_NOT_OWNER
        else:
            result = CommandResultCode.REJECTED_STALE_EPOCH
        self.results[result] += 1
        return result

    def reset(self) -> None:
        self.current_epoch = 0
        self.owner = Sender.RIG
        self.results.clear()
