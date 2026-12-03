"""Desktop profile, portable storage and background recommendation engine."""
import json
import os
import sys
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path
from pydantic import Field
from schemas.runtime import Contract, Conditions, Decision, Settings
from workflows.contests import KST, today_kst, canonical, canonical_term


class Profile(Contract):
    major: str = Field(default='', max_length=100)
    interests: list[str] = Field(default_factory=list, max_length=10)
    min_days: int = Field(default=14, ge=0, le=365)
    gemini_model: str = Field(default='gemini-3.5-flash-lite', pattern=r'^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$')
    individual: bool = False
    cash_prize: bool = False
    interval_hours: int = Field(default=6, ge=1, le=168)
    enabled: bool = True
    notifications: bool = True
    autostart: bool = False

    def conditions(self):
        return Conditions(student=True, individual=self.individual, cash_prize=self.cash_prize,
                          min_days=self.min_days, preferences=list(dict.fromkeys(canonical_term(t) for t in [self.major, *self.interests] if t.strip())))

    def request(self):
        return (f'저장된 프로필에 맞는 대학생 공모전 추천. 전공: {self.major or "미지정"}. '
                f'관심 분야: {", ".join(self.interests) or "미지정"}. '
                '관심 분야는 모두 동시에 필요한 필수 조건이 아니라 하나 이상 관련되면 되는 선호 조건입니다. '
                f'최소 준비 기간 {self.min_days}일. 개인 참가 필수: {self.individual}. '
                f'현금 상금 필수: {self.cash_prize}. '
                '전공명 단어 일치만으로 판단하지 말고 공고 본문의 활동과 전공의 관련성을 평가하세요. '
                '좋은 결과가 없으면 개수를 채우지 마세요.')


def data_directory():
    base = Path(os.environ.get('LOCALAPPDATA', str(Path.home() / 'AppData' / 'Local')))
    return base / 'ContestPilot' / 'user_data'


def migrate_legacy_data(target, candidates=None):
    """Copy known portable settings once; never replace a saved current key."""
    target = Path(target)
    if candidates is None:
        install = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[1]
        candidates = [install / 'user_data']
    files = ('profile.json', 'gemini-credentials.bin', 'calendar.json', 'notified.json', 'reminded.json')
    target.mkdir(parents=True, exist_ok=True)
    copied = []
    for source in map(Path, candidates):
        if source.resolve() == target.resolve():
            continue
        for name in files:
            if not (target / name).exists() and (source / name).is_file():
                shutil.copy2(source / name, target / name)
                copied.append(name)
    return copied


class Store:
    def __init__(self, root=None):
        self.root = Path(root) if root else data_directory()
        self.root.mkdir(parents=True, exist_ok=True)
        if root is None:
            migrate_legacy_data(self.root)

    def load(self, name, default):
        try:
            return json.loads((self.root / name).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return default

    def save(self, name, value):
        path = self.root / name
        temp = path.with_suffix('.tmp')
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(path)

    def profile(self):
        try:
            stored = self.load('profile.json', {})
            # Retain earlier profiles while removing the obsolete deadline range.
            stored = {k: v for k, v in stored.items() if k not in ('deadline_from', 'deadline_to')}
            return Profile.model_validate(stored)
        except ValueError:
            return Profile()

    def save_profile(self, profile):
        self.save('profile.json', profile.model_dump(mode='json'))


class ProfileModel:
    """Saved form conditions are authoritative, not reinterpreted by the LLM."""
    def __init__(self, model, profile):
        self.model, self.profile, self.label = model, profile, model.label

    def decide(self, observation, budget):
        if not observation['conditions_set']:
            return Decision(name='set_conditions', arguments={'conditions': self.profile.conditions().model_dump()}, purpose='저장된 프로필 조건 적용')
        decision = self.model.decide(observation, budget)
        if decision.name == 'set_conditions':
            decision.arguments = {'conditions': self.profile.conditions().model_dump()}
        return decision


def in_period(rows, profile, today=None):
    today = today or today_kst()
    selected = []
    for row in rows:
        try:
            deadline = date.fromisoformat(row.get('recruitment_end_date') or '')
        except ValueError:
            continue
        if (deadline - today).days < profile.min_days:
            continue
        selected.append(dict(row, remaining_days=(deadline - today).days))
    return selected


def identity(row):
    return canonical(row['source_url'])


def focus_month(rows, today=None):
    today = today or today_kst()
    deadlines = []
    for row in rows:
        try:
            value = date.fromisoformat(row.get('recruitment_end_date') or '')
            if value >= today:
                deadlines.append(value)
        except ValueError:
            continue
    if any((d.year, d.month) == (today.year, today.month) for d in deadlines) or not deadlines:
        return today.year, today.month
    first = min(deadlines)
    return first.year, first.month


def new_recommendations(rows, notified):
    return [r for r in rows if identity(r) not in set(notified)]


def due_reminders(rows, sent, today=None):
    today = today or today_kst()
    due = []
    for row in rows:
        try:
            days = (date.fromisoformat(row['recruitment_end_date']) - today).days
        except (ValueError, KeyError, TypeError):
            continue
        token = f'{identity(row)}|{today.isoformat()}'
        if days in (1, 3, 7) and token not in sent:
            due.append((row, days, token))
    return due


def refresh(profile, store, model=None, mode='live'):
    from agent.harness import Harness, load_settings
    from agent.models import GeminiModel
    model = model or GeminiModel(profile.gemini_model)
    settings = load_settings()
    # Calendar needs all good candidates, rather than filling a chat-sized list.
    settings.max_recommendations = 10
    result = Harness(ProfileModel(model, profile), settings=settings, output=store.root / 'runs').run(profile.request(), mode=mode)
    result['recommendations'] = in_period(result['recommendations'], profile)
    return result


def next_refresh(last_checked, interval_hours, now=None):
    now = now or datetime.now(KST)
    if not last_checked:
        return now
    try:
        previous = datetime.fromisoformat(last_checked)
        if previous.tzinfo is None:
            previous = previous.replace(tzinfo=KST)
        return previous + timedelta(hours=interval_hours)
    except ValueError:
        return now


def failure_message(result):
    for error in result.get('errors', []):
        if error.get('code') and error.get('message'):
            return error['message']
    reason = result.get('finish_reason')
    if reason == 'duplicate_tool_call':
        return '모델이 같은 동작을 반복해 탐색을 멈췄습니다. 키 인증 실패가 아닙니다.'
    if reason in ('token_limit', 'token_reservation_limit'):
        return '키 연결은 됐지만 이번 탐색의 사용량 제한에 도달했습니다.'
    if reason == 'time_limit':
        return '이번 공모전 확인 시간이 초과됐습니다. 잠시 뒤 다시 확인해 주세요.'
    if reason == 'model_or_validation_error':
        return '모델 응답 처리에 실패했습니다. 키 인증 실패로 확정된 것은 아닙니다.'
    return '공고를 조회하지 못했습니다. 사이트 연결 상태를 확인해 주세요.'
