"""combupy's agent skills, and the installer that copies them into a project.

Each subfolder here holding a `SKILL.md` is a skill, as coding agents such as Claude Code read
it from a project's `.claude/skills/` folder.

An installed skill holds a record of the files it was installed with (`RECORD`), so that a later
install tells a skill you edited, which it leaves as it is, from one an older combupy installed,
which it updates.
"""

from __future__ import annotations

import enum
import hashlib
import json
import shutil
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

SKILLS = Path(__file__).parent
"""The folder of the skills this version of combupy ships, one subfolder per skill."""

RECORD = ".combupy-installed.json"
"""The file in an installed skill's folder that records the digest of the files installed."""


class Outcome(enum.StrEnum):
    """What installing a skill did."""

    INSTALLED = "installed"
    """The skill wasn't there, and now is."""
    UP_TO_DATE = "up to date"
    """The skill was there already, as this version of combupy ships it."""
    UPDATED = "updated"
    """The skill was there as an older combupy installed it, and now is as this one ships it."""
    REPLACED = "replaced"
    """The skill was there with edits, and `force` replaced it."""
    KEPT = "kept"
    """The skill was there with edits, so it was left as it is."""


@dataclass(frozen=True)
class SkillInstall:
    """What installing one skill did, and where."""

    name: str
    path: Path
    outcome: Outcome


def skill_names() -> list[str]:
    """The names of the skills combupy ships, which are also their folders' names."""
    return sorted(path.parent.name for path in SKILLS.glob("*/SKILL.md"))


def install_skills(target: Path, *, force: bool = False) -> list[SkillInstall]:
    """Copy combupy's skills into `target`, one folder per skill, and say what each did.

    A skill that is there with edits is left as it is, unless `force` replaces it.
    """
    installs = []
    for name in skill_names():
        path = target / name
        installs.append(SkillInstall(name, path, install_skill(SKILLS / name, path, force)))
    return installs


def install_skill(source: Path, path: Path, force: bool) -> Outcome:
    if not path.exists():
        copy(source, path)
        return Outcome.INSTALLED
    shipped = digest(source)
    found = digest(path) if path.is_dir() else None
    if found == shipped:
        if recorded_digest(path) != shipped:
            write_record(path, shipped)
        return Outcome.UP_TO_DATE
    if found is not None and found == recorded_digest(path):
        outcome = Outcome.UPDATED
    elif force:
        outcome = Outcome.REPLACED
    else:
        return Outcome.KEPT
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink()
    copy(source, path)
    return outcome


def copy(source: Path, path: Path) -> None:
    shutil.copytree(source, path)
    write_record(path, digest(source))


def digest(folder: Path) -> str:
    """A digest of the files in a skill's folder, its record left out: their paths within it,
    and their contents."""
    hash = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path != folder / RECORD:
            hash.update(path.relative_to(folder).as_posix().encode() + b"\0")
            hash.update(hashlib.sha256(path.read_bytes()).digest())
    return f"sha256:{hash.hexdigest()}"


def recorded_digest(folder: Path) -> str | None:
    """The digest of the files a skill was installed with, as its record states it."""
    try:
        record = json.loads((folder / RECORD).read_text())
    except (OSError, ValueError):
        return None
    found = record.get("digest") if isinstance(record, dict) else None
    return found if isinstance(found, str) else None


def write_record(folder: Path, installed: str) -> None:
    record = {"combupy": version("combupy"), "digest": installed}
    (folder / RECORD).write_text(json.dumps(record, indent=2) + "\n")
