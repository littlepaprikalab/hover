"""Epoch arbiter: every row of the rule table in docs/03."""

from __future__ import annotations

from rig.arbiter import Arbiter
from rig.protocol import CommandResultCode as R
from rig.protocol import Sender

A, B = Sender.NODE_A, Sender.NODE_B


def test_first_command_makes_the_sender_owner() -> None:
    arb = Arbiter()
    assert arb.decide(A, 1, crashed=False) == R.ACCEPTED
    assert (arb.current_epoch, arb.owner) == (1, A)


def test_owner_keeps_being_accepted_at_the_same_epoch() -> None:
    arb = Arbiter()
    arb.decide(A, 1, crashed=False)
    assert arb.decide(A, 1, crashed=False) == R.ACCEPTED


def test_same_epoch_from_another_node_is_not_the_owner() -> None:
    arb = Arbiter()
    arb.decide(A, 1, crashed=False)
    assert arb.decide(B, 1, crashed=False) == R.REJECTED_NOT_OWNER
    assert arb.owner == A


def test_higher_epoch_takes_over() -> None:
    arb = Arbiter()
    arb.decide(A, 1, crashed=False)
    assert arb.decide(B, 2, crashed=False) == R.ACCEPTED
    assert (arb.current_epoch, arb.owner) == (2, B)


def test_stale_primary_is_rejected() -> None:
    arb = Arbiter()
    arb.decide(A, 1, crashed=False)
    arb.decide(B, 2, crashed=False)
    assert arb.decide(A, 1, crashed=False) == R.REJECTED_STALE_EPOCH
    assert (arb.current_epoch, arb.owner) == (2, B)


def test_a_higher_epoch_from_the_owner_is_accepted() -> None:
    arb = Arbiter()
    arb.decide(A, 1, crashed=False)
    assert arb.decide(A, 3, crashed=False) == R.ACCEPTED
    assert arb.current_epoch == 3


def test_crashed_rejects_everything_and_changes_nothing() -> None:
    arb = Arbiter()
    arb.decide(A, 1, crashed=False)
    assert arb.decide(B, 5, crashed=True) == R.REJECTED_CRASHED
    assert (arb.current_epoch, arb.owner) == (1, A)


def test_results_are_counted_and_reset_clears_state() -> None:
    arb = Arbiter()
    arb.decide(A, 1, crashed=False)
    arb.decide(B, 1, crashed=False)
    arb.decide(A, 1, crashed=False)
    assert arb.results[R.ACCEPTED] == 2
    assert arb.results[R.REJECTED_NOT_OWNER] == 1
    arb.reset()
    assert (arb.current_epoch, arb.owner) == (0, Sender.RIG)
    assert sum(arb.results.values()) == 0
