from dataclasses import dataclass, field
from schemas.runtime import Conditions


@dataclass
class Session:
    conditions: Conditions = field(default_factory=Conditions)
    records: dict = field(default_factory=dict)
    recommendations: list = field(default_factory=list)
    history: list = field(default_factory=list)
    mode: str | None = None


@dataclass
class RunState:
    request: str
    records: dict = field(default_factory=dict)
    searched: dict = field(default_factory=dict)
    detail_attempts: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    events: list = field(default_factory=list)
    candidates: list = field(default_factory=list)
    duplicates: list = field(default_factory=list)
    conflicts: list = field(default_factory=list)
    excluded: list = field(default_factory=list)
    iteration: int = 0
    prepared: bool = False
    conditions_set: bool = False
    finish_reason: str = ''
