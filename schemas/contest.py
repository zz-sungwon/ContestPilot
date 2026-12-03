from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone


@dataclass
class Contest:
    source: str
    source_url: str
    title: str | None = None
    organization: str | None = None
    host: str | None = None
    organizer: str | None = None
    categories: list[str] | None = None
    recruitment_start_date: str | None = None
    recruitment_end_date: str | None = None
    eligibility: str | None = None
    participation_mode: str | None = None
    prizes_and_benefits: str | None = None
    description: str | None = None
    official_website_url: str | None = None
    application_url: str | None = None
    collected_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    detail_status: str = 'not_tested'
    evidence: dict = field(default_factory=dict)

    def to_dict(self):
        return asdict(self)
