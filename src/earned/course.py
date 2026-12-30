"""Course packs: a whole course in one TOML file an instructor can read."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .gate import CONCEPT_NAMES, Gate, Policy, Target


@dataclass(frozen=True)
class Challenge:
    id: str
    skill: str
    title: str
    function: str
    prompt: str
    starter: str
    reference: str
    tests: tuple
    fuzz: tuple = ()
    forbid: tuple[str, ...] = ()
    forbid_names: tuple[str, ...] = ()
    forbid_ops: tuple[str, ...] = ()
    defense: tuple[dict, ...] = ()


@dataclass(frozen=True)
class Skill:
    id: str
    name: str
    summary: str
    requires: tuple[str, ...]
    challenges: tuple[Challenge, ...]
    example: dict | None = None


@dataclass
class Course:
    id: str
    code: str
    title: str
    skills: tuple[Skill, ...]
    targets: tuple[Target, ...]
    files: dict[str, str] = field(default_factory=dict)
    tutor_notes: str = ""

    def skill(self, skill_id: str) -> Skill | None:
        return next((s for s in self.skills if s.id == skill_id), None)

    def challenge(self, challenge_id: str) -> Challenge | None:
        for skill in self.skills:
            for challenge in skill.challenges:
                if challenge.id == challenge_id:
                    return challenge
        return None

    def available(self, earned: set[str]) -> set[str]:
        return {s.id for s in self.skills if s.id not in earned and set(s.requires) <= earned}

    def policy(self) -> Policy:
        challenge_targets = tuple(
            Target(c.function, c.skill, c.reference) for s in self.skills for c in s.challenges
        )
        return Policy(frozenset(s.id for s in self.skills), self.targets + challenge_targets)

    def gate(self) -> Gate:
        return Gate(self.policy())


class CourseError(ValueError):
    pass


def bundled_courses() -> Path:
    return Path(__file__).parent / "courses"


def load_course(source: str | Path) -> Course:
    path = Path(source)
    if not path.exists():
        path = bundled_courses() / str(source)
    if path.is_dir():
        path = path / "course.toml"
    if not path.is_file():
        raise CourseError(f"no course found at {source}")
    raw = tomllib.loads(path.read_text(encoding="utf-8"))

    skills = []
    for entry in raw.get("skills", []):
        if entry["id"] not in CONCEPT_NAMES:
            raise CourseError(
                f"skill '{entry['id']}' has no detector; choose from {', '.join(CONCEPT_NAMES)}"
            )
        challenges = tuple(
            Challenge(
                id=c["id"], skill=entry["id"], title=c["title"], function=c["function"],
                prompt=c["prompt"].strip(), starter=c["starter"], reference=c["reference"],
                tests=tuple((tuple(args), expected) for args, expected in c["tests"]),
                fuzz=tuple(c.get("fuzz", ())), forbid=tuple(c.get("forbid", ())),
                forbid_names=tuple(c.get("forbid_names", ())), forbid_ops=tuple(c.get("forbid_ops", ())),
                defense=tuple(c.get("defense", ())),
            )
            for c in entry.get("challenges", [])
        )
        if not challenges:
            raise CourseError(f"skill '{entry['id']}' has no challenge, so it could never be earned")
        skills.append(
            Skill(entry["id"], entry.get("name", CONCEPT_NAMES[entry["id"]]), entry.get("summary", ""),
                  tuple(entry.get("requires", ())), challenges, entry.get("example"))
        )
    known = {s.id for s in skills}
    for skill in skills:
        missing = set(skill.requires) - known
        if missing:
            raise CourseError(f"skill '{skill.id}' requires unknown skill(s): {', '.join(sorted(missing))}")

    targets = tuple(
        Target(t["name"], t["concept"], t["reference"], bool(t.get("graded", False)),
               tuple(t.get("shortcuts", ())))
        for t in raw.get("targets", [])
    )
    return Course(
        id=raw["id"], code=raw.get("code", raw["id"]), title=raw["title"], skills=tuple(skills),
        targets=targets, files=dict(raw.get("files", {})), tutor_notes=raw.get("tutor_notes", ""),
    )
