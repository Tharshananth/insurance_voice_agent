import shutil
from datetime import date

import pytest

from actions import run_actions
from brain import CallState, ClaimsBrain
from brain.machine import Aux
from mock_backend import MockBackend

TODAY = date(2026, 6, 1)


class Sim:
    """Plays a call the way agent.py does: propose, commit, then run actions, then auto states."""

    def __init__(self, tmp_path, call_id="t1"):
        shutil.copy("data/customers.json", tmp_path / "customers.json")
        self.backend = MockBackend(tmp_path, today=TODAY)
        self.brain = ClaimsBrain(self.backend, today=TODAY)
        self.state = CallState(call_id=call_id)
        self.replies: list[str] = []
        self.proposals = []
        self.say("")  # greeting

    def say(self, text, aux=None, heard=None):
        p = self.brain.propose(self.state, text, None, aux)
        self.proposals.append(p)
        reply = p.reply_text
        if heard is False:
            return reply
        self.state = self.brain.commit(self.state, p, reply)
        if p.actions:
            self.state = self.brain.apply_results(
                self.state, run_actions(self.backend, self.state.call_id, self.state.slots, p.actions))
        self.replies.append(reply)
        if self.brain.spec(self.state).auto:
            follow = self.brain.propose(self.state, "")
            self.proposals.append(follow)
            self.state = self.brain.commit(self.state, follow, follow.reply_text)
            if follow.actions:
                self.state = self.brain.apply_results(
                    self.state, run_actions(self.backend, self.state.call_id, self.state.slots, follow.actions))
            self.replies.append(follow.reply_text)
            reply = f"{reply} {follow.reply_text}"
        return reply

    def say_all(self, *texts):
        return [self.say(t) for t in texts]


@pytest.fixture
def sim(tmp_path):
    return Sim(tmp_path)


@pytest.fixture
def make_sim(tmp_path_factory):
    return lambda: Sim(tmp_path_factory.mktemp("d"))
