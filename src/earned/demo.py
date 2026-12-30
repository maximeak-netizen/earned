"""Seed a workspace for showing the harness: one student to play, one class to look at.

Everything generated here is marked ``simulated`` and labelled as such wherever
it appears. It exists so the instructor view has something in it.
"""

from __future__ import annotations

import random
import secrets

from .store import Store, Student

PLAYER = "Maya"
PLAYER_SKILLS = ["conditionals", "loops", "functions"]
_CLASS_SIZE = 23
# how likely a simulated student is to have proven each skill, given its prerequisites
_ODDS = {"conditionals": .97, "loops": .88, "functions": .86, "recursion": .45, "dictionaries": .66,
         "comprehensions": .5, "exceptions": .55, "classes": .3}


def seed(store: Store, *, seed_value: int = 7) -> Student:
    """Return the playable student, creating the demo class on first use."""
    for student in store.all():
        if student.name == PLAYER and not student.state["simulated"]:
            return student
    player = store.enroll(PLAYER, PLAYER_SKILLS)
    rng = random.Random(seed_value)
    for number in range(1, _CLASS_SIZE + 1):
        _simulate(store, f"Student {number:02d}", rng)
    return player


def _simulate(store: Store, name: str, rng: random.Random) -> None:
    student = store.enroll(name, simulated=True)
    for skill in store.course.skills:
        if not set(skill.requires) <= student.earned:
            continue
        passed = rng.random() < _ODDS.get(skill.id, .5)
        tries = rng.choice([1, 1, 1, 2, 2, 3])
        if not passed and rng.random() < .35:
            continue  # never tried
        student.state["attempts"][skill.id] = {"tries": tries, "passed": passed}
        if passed:
            student.grant(skill.id, {"how": "proof", "simulated": True})
        elif rng.random() < .7:
            item = {"id": secrets.token_hex(5), "channel": "chat", "labels": [skill.name],
                    "lines": rng.randint(3, 9), "rules": ["locked"], "simulated": True}
            student.ledger.append("sealed", item)
            student.state["stats"]["sealed"] += 1
    student.save()
