"""Deterministic evidence handling; unknown never means eligible."""
import copy
import re
from datetime import datetime, timezone, timedelta, date
from difflib import SequenceMatcher
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

KST = timezone(timedelta(hours=9))


def today_kst():
    return datetime.now(KST).date()


def canonical(url):
    p = urlsplit(url)
    query = urlencode(sorted((k, v) for k, v in parse_qsl(p.query) if k not in ('utm_source', 'utm_medium', 'utm_campaign')))
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip('/'), query, ''))


def text(record):
    return '\n'.join(str(record.get(k) or '') for k in ('title', 'organization', 'categories', 'description', 'eligibility', 'participation_mode', 'prizes_and_benefits'))


def normalize(value):
    return re.sub(r'[^a-z0-9가-힣]', '', (value or '').lower())


TERM_GROUPS = (
    ('해커톤', '헤커톤', 'hackathon'),
    ('AI', '인공지능', '인공 지능'),
    ('공공데이터', '공공 데이터', '공공데이타', 'public data', 'open data'),
    ('컴퓨터공학', '컴퓨터공학과', '컴퓨터 공학과', '컴공'),
)


def canonical_term(term):
    key = re.sub(r'\s+', '', term).casefold()
    for group in TERM_GROUPS:
        if any(key == re.sub(r'\s+', '', alias).casefold() for alias in group):
            return group[0]
    return term.strip()


def contains_term(term, body):
    canonical = canonical_term(term)
    variants = next((g for g in TERM_GROUPS if g[0] == canonical), (term,))
    for variant in variants:
        if re.fullmatch(r'[A-Za-z0-9 +#.-]+', variant):
            if re.search(r'(?<![A-Za-z0-9])' + re.escape(variant) + r'(?![A-Za-z0-9])', body, re.I):
                return True
        elif re.sub(r'\s+', '', variant).casefold() in re.sub(r'\s+', '', body).casefold():
            return True
    return False


def title_key(record):
    title = record.get('title') or ''
    prefix = re.match(r'^\[([^]]+)\]\s*', title)
    if prefix and normalize(prefix[1]) == normalize(record.get('organization')):
        title = title[prefix.end():]
    return normalize(title)


def deduplicate(records):
    kept, duplicates, possible, conflicts = [], [], [], []
    for record in records:
        match = None
        for other in kept:
            same_url = canonical(record['source_url']) == canonical(other['source_url'])
            same_title = title_key(record) == title_key(other) and bool(record.get('title'))
            same_org = bool(record.get('organization')) and normalize(record['organization']) == normalize(other.get('organization'))
            if same_url or (same_title and same_org):
                match = other
                break
            if SequenceMatcher(None, normalize(record.get('title')), normalize(other.get('title'))).ratio() > .85:
                possible.append([other['id'], record['id']])
        if match:
            duplicates.append([match['id'], record['id']])
            for field in ('recruitment_start_date', 'recruitment_end_date', 'eligibility', 'participation_mode', 'prizes_and_benefits'):
                a, b = match.get(field), record.get(field)
                if a and b and a != b:
                    conflicts.append({'ids': [match['id'], record['id']], 'field': field, 'values': [a, b]})
            # Keep each source intact; no cross-source fact synthesis.
            match.setdefault('alternate_sources', []).append(copy.deepcopy(record))
        else:
            kept.append(copy.deepcopy(record))
    return {'records': kept, 'duplicates': duplicates, 'possible_duplicates': possible, 'conflicts': conflicts}


def eligibility(record, conditions, today=None):
    today = today or today_kst()
    failed, unknown = [], []
    end = record.get('recruitment_end_date')
    days = None
    try:
        days = (date.fromisoformat(end) - today).days
        if days < conditions.min_days:
            failed.append('마감 지남' if days < 0 else f'남은 기간 {conditions.min_days}일 미만')
    except (ValueError, TypeError):
        unknown.append('마감일 미확인')
    body = text(record)
    if conditions.student:
        value = record.get('eligibility') or ''
        if re.search(r'대학생\s*(?:제외|불가)|고등학생만|직장인만', value):
            failed.append('대학생 참가 불가')
        elif not re.search(r'대학|누구나|제한\s*없|일반인', value):
            unknown.append('대학생 참가 자격 미확인')
        # Additional age/region/major rules must be reviewed, even with a broad target tag.
        if re.search(r'만\s*\d+\s*세|거주|소재|전공자|학과|졸업|재학|휴학', value):
            unknown.append('학적·나이·지역·전공 등 세부 자격 확인 필요')
    if conditions.individual:
        value = record.get('participation_mode') or ''
        if re.search(r'개인\s*(?:참가\s*)?(?:불가|불가능)|팀만|팀\s*전용|개인\s*참가\s*불허', value):
            failed.append('개인 참가 불가')
        elif re.search(r'개인\s*(?:\(\s*1명\s*\))?\s*(?:참가|또는|및|/)|최소\s*1명|1인\s*(?:참가|가능)', value):
            pass
        elif re.search(r'(?:최소|이상)\s*[2-9]\s*(?:인|명)|[2-9]\s*(?:인|명)\s*이상', value):
            failed.append('팀 인원 조건 불일치')
        else:
            unknown.append('개인 참가 미확인')
    if conditions.cash_prize:
        value = record.get('prizes_and_benefits') or ''
        if re.search(r'상금\s*없|무상금', value):
            failed.append('상금 없음')
        elif not re.search(r'\d[\d,]*(?:\s*만)?\s*원|현금\s*\d', value):
            unknown.append('현금 상금 미확인')
        elif re.search(r'상품권|기프티콘|기프\s*트|헤드폰|이어폰|워치', value):
            unknown.append('현금 상금과 현물·상품권 혜택 구분 확인 필요')
    for term in conditions.required_terms:
        if not contains_term(term, body):
            unknown.append(f'필수 조건 근거 미확인: {term}')
    if not record.get('description'):
        unknown.append('상세 본문 미확인')
    if not re.search(r'공모|경진|챌린지|대회|해커톤', record.get('title') or ''):
        unknown.append('공모전 해당 여부 미확인')
    if record.get('conflicts'):
        unknown.append('출처 간 정보 충돌')
    # Source dates and prose may describe different submission stages.
    dates = re.findall(r'20\d{2}[.년/-]\s*\d{1,2}[.월/-]\s*\d{1,2}', record.get('description') or '')
    if dates:
        parsed = []
        for raw in dates:
            parts = re.findall(r'\d+', raw)
            try:
                parsed.append(date(*map(int, parts)).isoformat())
            except ValueError:
                continue
        # A deadline-only announcement says nothing about the start date. Missing
        # corroboration is not a contradiction with source metadata.
        body = record.get('description') or ''
        end_conflict = bool(record.get('recruitment_end_date') and record['recruitment_end_date'] not in parsed
                            and re.search(r'마감|(?:접수|모집|응모|신청)\s*(?:기간|일정)', body))
        start_conflict = bool(len(set(parsed)) >= 2 and record.get('recruitment_start_date')
                              and record['recruitment_start_date'] not in parsed
                              and re.search(r'(?:접수|모집|응모|신청)\s*기간', body))
        if end_conflict or start_conflict:
            unknown.append('구조화 일정과 본문 일정 불일치 또는 접수 단계 차이')
    return {'status': 'excluded' if failed else 'needs_confirmation' if unknown else 'eligible',
            'excluded_reasons': failed, 'needs_confirmation': unknown, 'remaining_days': days}


def filter_records(records, conditions, today=None):
    accepted, excluded = [], []
    for item in records:
        row = copy.deepcopy(item)
        row.update(eligibility(row, conditions, today))
        (excluded if row['status'] == 'excluded' else accepted).append(row)
    return {'records': accepted, 'excluded': excluded}


def rank(records, conditions, assessments=()):
    """LLM relevance 0..60 requires an exact source quote. Completeness 0..40."""
    by_id = {a.contest_id: a for a in assessments}
    ranked = []
    for item in records:
        row = copy.deepcopy(item)
        body = text(row)
        a = by_id.get(row['id'])
        matched = [p for p in conditions.preferences if contains_term(p, body)]
        relevance = min(60, len(matched) * 20) if conditions.preferences else 30
        reasons = [f'공고에 선호 표현 확인: {p}' for p in matched]
        if a and a.quote in body:
            relevance = a.relevance
            reasons = [f'공고 근거: {a.quote}']
        elif a:
            # Discard unsupported model scoring. Do not change independently
            # verified eligibility because a relevance quote was paraphrased.
            row.setdefault('assessment_warnings', []).append('모델 평가 근거 불일치: 해당 평가 폐기')
        fields = ('organization', 'recruitment_end_date', 'eligibility', 'participation_mode', 'prizes_and_benefits')
        completeness = sum(bool(row.get(k)) for k in fields) * 8
        row.update(score=relevance + completeness, score_breakdown={'relevance': relevance, 'completeness': completeness},
                   reasons=reasons or ['공고의 확인된 기본 정보 기준; 관심 분야 적합성은 추가 확인 필요'])
        ranked.append(row)
    return sorted(ranked, key=lambda x: (x['status'] == 'eligible', x['score']), reverse=True)


def select_recommendations(records, conditions, settings):
    """Never pad results with unknown eligibility or unrelated low scoring items."""
    selected = [r for r in records if r.get('status') == 'eligible'
                and not r.get('needs_confirmation')
                and r.get('score', 0) >= settings.min_recommendation_score
                and (not conditions.preferences or r.get('score_breakdown', {}).get('relevance', 0) >= settings.min_relevance)]
    return sorted(selected, key=lambda r: r['score'], reverse=True)[:settings.max_recommendations]
