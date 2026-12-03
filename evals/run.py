"""Reproducible engineering evals. No paid API calls or invented LLM quality scores."""
import copy
import json
import platform
import statistics
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch
from agent.harness import Harness, ROOT
from agent.models import MockModel
from agent.state import Session
from schemas.runtime import Conditions, Decision, Settings
from tools.registry import Sources
from tools.offline import offline_path
from workflows.contests import deduplicate, filter_records


class Script:
    label = 'scripted eval (not LLM)'
    def __init__(self, *steps):
        self.steps = iter(steps)
    def decide(self, observation, budget):
        return next(self.steps)


def action(name, **arguments):
    return Decision(name=name, arguments=arguments)


def conditions(**kwargs):
    return action('set_conditions', conditions=Conditions(**kwargs).model_dump())


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    target = ROOT / 'evals' / 'artifacts'
    target.mkdir(parents=True, exist_ok=True)
    settings = Settings(today=date(2026, 11, 30))
    harness = Harness(MockModel(), output=target / 'runs', settings=settings)
    runs, cases = [], []

    def record(name, result, checks, kind='offline fixture + mock planner'):
        runs.append(result)
        cases.append({'scenario': name, 'kind': kind, 'passed': all(checks.values()), 'checks': checks, 'run_id': result['run_id']})

    major = harness.run('컴퓨터공학과 대학생이 참가할 공모전 찾아줘')
    record('1. 전공 조건 검색', major, {'student_extracted': major['conditions']['student'], 'major_preference': '컴퓨터' in major['conditions']['preferences'], 'no_weak_padding': all(r['score'] >= settings.min_recommendation_score and r['score_breakdown']['relevance'] >= settings.min_relevance for r in major['recommendations'])})
    individual = harness.run('대학생 개인 참가 가능한 공모전만 추천해줘')
    record('2. 개인 참가', individual, {'individual_extracted': individual['conditions']['individual'], 'unknown_not_eligible': all(r['status'] != 'eligible' or not r['needs_confirmation'] for r in individual['recommendations'])})
    deadline = harness.run('상금이 있고 마감일까지 2주 이상 남은 공모전')
    record('3. 마감 기간', deadline, {'14_days': deadline['conditions']['min_days'] == 14, 'date_rule': all(r['remaining_days'] is None or r['remaining_days'] >= 14 for r in deadline['recommendations'])})
    detail = harness.run('공모전 추천')
    record('4. 정보 부족 시 상세 조회', detail, {'details_requested': detail['metrics']['detail_calls'] > 0, 'detail_results': detail['metrics']['detail_successes'] > 0, 'action_recorded': any(e.get('tool') == 'get_contest_detail' for e in detail['events'])})

    original = json.loads(offline_path(ROOT, 'campuspick').read_text(encoding='utf-8'))['records'][0]
    row = dict(original, id=original['source_url'], data_mode='offline')
    other = copy.deepcopy(row)
    other['id'] = 'duplicate-capture'
    session = Session(mode='offline', records={row['id']: row, other['id']: other})
    duplicate = Harness(Script(conditions(), action('deduplicate_contests'), action('finish')), output=target / 'runs', settings=settings).run('중복 제거', session)
    record('5. 동일 공모전 중복 제거', duplicate, {'one_removed': duplicate['metrics']['duplicates'] == 1, 'one_result': len(duplicate['recommendations']) == 1}, 'offline fixture duplicated as fault fixture')

    empty = Harness(Script(conditions(), action('search_contests', sites=['linkareer'], query='__missing__'), action('finish')), output=target / 'runs', settings=settings).run('없는 공모전')
    record('6. 검색 결과 없음', empty, {'normal_empty': empty['finish_reason'] == 'no_results', 'no_fabrication': empty['recommendations'] == []})

    real_search = Sources.search
    def outage(source, site, limit, query):
        if site == 'linkareer':
            return {'site': site, 'status': 'failed', 'records': [], 'reason': 'Injected outage'}
        return real_search(source, site, limit, query)
    with patch.object(Sources, 'search', outage):
        failed_source = harness.run('대학생 공모전')
    record('7. 단일 소스 장애', failed_source, {'failed_recorded': failed_source['sources']['linkareer']['status'] == 'failed', 'other_sources_used': failed_source['metrics']['collected'] == 20}, 'injected source outage + remaining offline fixtures')

    limited = Harness(Script(conditions(), action('search_contests', sites=['linkareer'])), output=target / 'runs', settings=Settings(max_iterations=2, today=settings.today)).run('공모전')
    record('8. 최대 반복 제한', limited, {'bounded': limited['metrics']['iterations'] == 2, 'reason': limited['finish_reason'] == 'iteration_limit'})

    session = Session()
    harness.run('컴퓨터공학과 대학생 공모전', session)
    followup = harness.run('앞에서 추천한 공모전 중 혼자 가능한 것만 다시 보여줘', session)
    record('9. 후속 대화 재사용', followup, {'previous_student': followup['conditions']['student'], 'new_individual': followup['conditions']['individual'], 'no_new_list': not any(e.get('tool') == 'search_contests' for e in followup['events'])})

    session = Session(mode='offline', records={row['id']: row})
    hallucination = Harness(Script(conditions(), action('finish', assessments=[{'contest_id': row['id'], 'relevance': 60, 'quote': '가짜 상금 999억원'}])), output=target / 'runs', settings=settings).run('공모전', session)
    considered = hallucination['considered_candidates'][0]
    record('10. 없는 사실 생성 방지', hallucination, {'bad_quote_score_discarded': considered['score_breakdown']['relevance'] != 60, 'bad_quote_discarded': '가짜 상금' not in ' '.join(considered['reasons']), 'source_prize_unchanged': considered['prizes_and_benefits'] == original['prizes_and_benefits']}, 'injected false model assessment + offline fixture')

    gold = {}
    for site in ('linkareer', 'allforyoung', 'campuspick'):
        for row in json.loads(offline_path(ROOT, site).read_text(encoding='utf-8'))['records']:
            gold[row['source_url']] = row
    fact_fields = ('title', 'organization', 'recruitment_start_date', 'recruitment_end_date', 'eligibility', 'participation_mode', 'prizes_and_benefits')
    grounded, checked = 0, 0
    eligible = []
    for run in runs:
        for row in run['recommendations']:
            for field in fact_fields:
                if row.get(field) is not None:
                    checked += 1
                    grounded += row[field] == gold[row['source_url']][field]
            if row['status'] == 'eligible':
                eligible.append((row, Conditions.model_validate(run['conditions'])))
    valid = sum(not filter_records([r], c, settings.today)['excluded'] and not r['needs_confirmation'] for r, c in eligible)
    report = {'evaluated_at': datetime.now(timezone.utc).isoformat(), 'reference_date_kst': str(settings.today), 'python': platform.python_version(),
        'mode': 'offline', 'datasets': {site: ('synthetic' if offline_path(ROOT, site).parent.name == 'sample_data' else 'private_capture') for site in ('linkareer', 'allforyoung', 'campuspick')},
        'real_llm_tested': False, 'live_network_used': False,
        'cases': cases, 'passed': sum(c['passed'] for c in cases), 'total': len(cases),
        'metrics': {'scenario_completion_rate': sum(c['passed'] for c in cases) / len(cases),
                    'mandatory_rule_consistency': valid / len(eligible) if eligible else None,
                    'mandatory_denominator': len(eligible), 'fact_field_match_rate': grounded / checked if checked else None,
                    'fact_fields_checked': checked, 'duplicate_fixture_accuracy': float(cases[4]['passed']),
                    'detail_selection_fixture_pass': cases[3]['passed'],
                    'average_tool_calls': statistics.mean(r['metrics']['tool_calls'] for r in runs),
                    'average_elapsed_seconds': statistics.mean(r['metrics']['elapsed_seconds'] for r in runs)},
        'interpretation': ['공학적 회귀 평가이며 실제 LLM 의미 판단의 정확도 측정이 아님',
                           '조건 일관성은 같은 결정론적 검사기를 재적용한 지표; 독립적인 사람 평가가 아님',
                           '사실 일치율은 기본 필드를 선택된 오프라인 데이터와 비교; 합성 여부는 datasets에 표시; 추천 의미의 품질은 평가하지 않음',
                           '중복·도구 선택 지표는 명시적 단일 픽스처 검사이며 일반화된 정확도 추정이 아님']}
    (target / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report['passed'] == report['total'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
