"""Observe -> model decision -> validated action -> deterministic evaluation."""
import copy
import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from agent.state import Session, RunState
from guardrails.budget import Budget, BudgetExceeded
from schemas.runtime import Settings, UpdateConditions, Finish, Empty
from tools.registry import Sources, Registry, CONTRACTS
from tools.offline import offline_path
from workflows.contests import rank, today_kst, select_recommendations, contains_term, text as contest_text

ROOT = Path(__file__).resolve().parents[1]


def load_settings():
    return Settings.model_validate(json.loads((ROOT / 'config.json').read_text(encoding='utf-8')))


def safe(value):
    """Redact secrets in every persisted string, including user-supplied values."""
    if isinstance(value, dict):
        return {k: '[REDACTED]' if re.search(r'api.?key|authorization|password|secret', k, re.I) else safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [safe(v) for v in value]
    if isinstance(value, str):
        import os
        for name in ('OPENAI_API_KEY', 'GEMINI_API_KEY', 'GOOGLE_API_KEY'):
            key = os.getenv(name)
            if key:
                value = value.replace(key, '[REDACTED]')
        value = re.sub(r'sk-[A-Za-z0-9_-]+', '[REDACTED]', value)
        value = re.sub(r'AIza[A-Za-z0-9_-]{20,}', '[REDACTED]', value)
        value = re.sub(r'(?i)(bearer\s+)[^\s"\']+', r'\1[REDACTED]', value)
    return value


class Harness:
    def __init__(self, model, root=ROOT, output=None, settings=None, on_event=None):
        self.model, self.root = model, Path(root)
        self.output = Path(output) if output else self.root / 'runs'
        self.settings = settings or load_settings()
        self.on_event = on_event

    def run(self, request, session=None, mode='offline'):
        if mode not in ('offline', 'live'):
            raise ValueError('mode must be offline or live')
        if not request.strip() or len(request) > 4000:
            raise ValueError('요청은 1~4000자로 입력하세요')
        session = session if session is not None else Session()
        # Prevent an offline record from being presented as newly live-verified.
        if session.mode and session.mode != mode:
            session.records, session.recommendations = {}, []
        session.mode = mode
        run_id = uuid.uuid4().hex
        run_dir = self.output / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        budget = Budget(self.settings)
        state = RunState(request=request, records=copy.deepcopy(session.records))
        sources = Sources(self.root, mode, run_dir, budget)
        if mode == 'offline':
            # Restore source cache for follow-up detail retrieval, without a new search.
            for site in {r['source'] for r in state.records.values()}:
                path = offline_path(self.root, site)
                if path.exists():
                    sources.cache[site] = json.loads(path.read_text(encoding='utf-8'))['records']
        registry = Registry(sources, session, state, self.settings.today or today_kst())
        log_path = run_dir / 'agent.jsonl'

        def event(kind, **data):
            row = safe({'run_id': run_id, 'at': datetime.now(timezone.utc).isoformat(), 'event': kind,
                        'iteration': state.iteration, 'tool_count': budget.tools, 'tokens': budget.tokens,
                        'elapsed_seconds': round(time.monotonic() - budget.started, 4), **data})
            state.events.append(row)
            with log_path.open('a', encoding='utf-8') as file:
                file.write(json.dumps(row, ensure_ascii=False) + '\n')
            if self.on_event:
                self.on_event(row)

        event('started', mode=mode, model=self.model.label)
        try:
            for iteration in range(1, self.settings.max_iterations + 1):
                state.iteration = iteration
                budget.check()
                observation = self.observe(state, session, sources)
                decision = self.model.decide(observation, budget)
                budget.check()
                purposes = {'set_conditions': '사용자 필수·선호 조건 추출 및 이전 조건 반영',
                            'search_contests': '선택한 소스의 제한된 목록 탐색',
                            'get_contest_detail': '정보가 부족한 후보의 상세 근거 확인',
                            'get_contest_details': '선택한 여러 후보의 상세 근거 묶음 확인',
                            'deduplicate_contests': '동일 공고와 출처 간 충돌 확인',
                            'filter_contests': '현재 필수 조건 재평가', 'finish': '관련 후보 선택 및 탐색 종료'}
                event('decision', action=decision.name, purpose=decision.purpose or purposes.get(decision.name, '알 수 없는 도구 선택'), model_tokens=decision.tokens)
                before = time.monotonic()
                if decision.name == 'set_conditions':
                    budget.tool(decision.name, decision.arguments)
                    parsed = UpdateConditions.model_validate(decision.arguments)
                    session.conditions = parsed.conditions
                    state.conditions_set = True
                    registry.filter_contests(Empty())
                    event('conditions', conditions=session.conditions.model_dump())
                elif decision.name == 'finish':
                    if not state.conditions_set:
                        raise ValueError('conditions_not_set')
                    args = Finish.model_validate(decision.arguments)
                    registry.filter_contests(Empty())
                    if args.selected_ids is not None:
                        known = {r['id'] for r in state.candidates}
                        if not set(args.selected_ids).issubset(known):
                            raise ValueError('unknown_or_excluded_selection')
                        state.candidates = [r for r in state.candidates if r['id'] in args.selected_ids]
                    state.candidates = rank(state.candidates, session.conditions, args.assessments)
                    selected = select_recommendations(state.candidates, session.conditions, self.settings)
                    state.finish_reason = 'sufficient_results' if selected else 'no_suitable_results' if state.candidates else 'no_results'
                    event('finish_decision', reason=state.finish_reason)
                    break
                else:
                    if not state.conditions_set:
                        raise ValueError('conditions_not_set')
                    args = decision.arguments
                    if decision.name in CONTRACTS:
                        try:
                            args = CONTRACTS[decision.name][0].model_validate(args).model_dump()
                        except ValueError:
                            pass
                    budget.tool(decision.name, args)
                    result = registry.execute(decision.name, decision.arguments)
                    response_count = result.data.get('returned_count', len(result.data.get('records', [])))
                    if decision.name == 'get_contest_detail':
                        response_count = int(result.data.get('status') == 'success')
                    event('tool', tool=decision.name, arguments=decision.arguments, ok=result.ok,
                          error=result.error, result_count=response_count, collected=len(state.records), result_status=result.data.get('status'),
                          duration_seconds=round(time.monotonic() - before, 4))
                    if not result.ok:
                        state.errors.append({'tool': decision.name, 'error': result.error})
                    # Deterministic workflow evaluation, not an additional model/tool call.
                    registry.filter_contests(Empty())
                    event('evaluation', candidates=len(state.candidates), excluded=len(state.excluded),
                          collected=len(state.records), details=sum(r.get('detail_status') == 'success' for r in state.records.values()),
                          duplicate_count=len(state.duplicates), conflicts=len(state.conflicts))
            if not state.finish_reason:
                state.finish_reason = 'iteration_limit'
        except BudgetExceeded as exc:
            state.finish_reason = str(exc)
            event('guard', reason=state.finish_reason)
        except Exception as exc:
            state.finish_reason = 'model_or_validation_error'
            # Never serialize exception bodies, API response text, or credentials.
            detail = {'error': type(exc).__name__}
            from agent.models import GeminiAPIError
            if isinstance(exc, GeminiAPIError):
                detail.update(code=exc.code, message=exc.user_message)
            elif isinstance(exc, ValueError) and str(exc) == 'missing_gemini_api_key':
                detail.update(code='missing_api_key', message='설정에 Gemini API 키를 입력해 주세요.')
            state.errors.append(detail)
            event('error', error_type=type(exc).__name__)
        if not state.conditions_set:
            # An unparsed request has no trustworthy applicable conditions.
            state.candidates = []
        elif state.finish_reason not in ('sufficient_results', 'no_suitable_results', 'no_results'):
            registry.filter_contests(Empty())
            state.candidates = rank(state.candidates, session.conditions)
        elapsed = round(time.monotonic() - budget.started, 4)
        result = {'run_id': run_id, 'mode': mode, 'model': self.model.label,
                  'as_of_kst': str(self.settings.today or today_kst()),
                  'conditions': session.conditions.model_dump(),
                  'recommendations': select_recommendations(state.candidates, session.conditions, self.settings),
                  'considered_candidates': state.candidates,
                  'excluded': state.excluded, 'sources': state.searched, 'errors': state.errors,
                  'unqueried_sources': [site for site in ('linkareer', 'allforyoung', 'campuspick') if site not in state.searched],
                  'duplicates': state.duplicates, 'conflicts': state.conflicts, 'finish_reason': state.finish_reason,
                  'metrics': {'iterations': state.iteration, 'tool_calls': budget.tools, 'tokens': budget.tokens,
                              'elapsed_seconds': elapsed, 'collected': len(state.records), 'detail_calls': len(state.detail_attempts),
                              'detail_successes': sum(r.get('detail_status') == 'success' for r in state.records.values()),
                              'duplicates': len(state.duplicates)},
                  'limitations': ['링커리어 검증된 최대 5페이지·100건, 캠퍼스픽 현재 공개 목록; 전체 웹 검색 아님',
                                 '오프라인은 2026-11-30 PoC 캡처; 최신 공고 검증 아님' if mode == 'offline' else '실시간 접근 실패 시 오프라인으로 자동 전환하지 않음',
                                 '확인 필요 결과는 필수 조건 충족이 보장되지 않음',
                                 '적합도는 상대적 추천 점수이며 합격 확률이 아님']}
        session.records = copy.deepcopy(state.records)
        session.recommendations = copy.deepcopy(result['recommendations'])
        session.history.append({'request': request, 'conditions': session.conditions.model_dump(), 'ids': [r['id'] for r in session.recommendations]})
        session.history = session.history[-10:]
        event('completed', reason=state.finish_reason, metrics=result['metrics'])
        result['events'] = state.events
        (run_dir / 'result.json').write_text(json.dumps(safe(result), ensure_ascii=False, indent=2), encoding='utf-8')
        return result

    def observe(self, state, session, sources):
        records = []
        fields = ('id', 'source', 'title', 'organization', 'description', 'eligibility', 'participation_mode',
                  'prizes_and_benefits', 'recruitment_end_date', 'detail_status')
        preferences = session.conditions.preferences
        def priority(row):
            match = sum(contains_term(p, contest_text(row)) for p in preferences)
            return match * 10 + (5 if row.get('detail_status') == 'success' else 0)
        shortlist = sorted(state.records.values(), key=priority, reverse=True)[:24]
        shortlist_ids = {r['id'] for r in shortlist}
        for row in shortlist:
            r = {k: row.get(k) for k in fields}
            if sources.mode == 'offline':
                saved = next((x for x in sources.cache.get(row['source'], []) if x['source_url'] == row['id']), {})
                r['detail_available'] = saved.get('detail_status') == 'success'
            else:
                r['detail_available'] = row['source'] != 'allforyoung' and row['source'] not in sources.blocked and sources.detail_counts.get(row['source'], 0) < self.settings.max_details_per_source
            if r['description']:
                r['description'] = r['description'][:1000]
            for field, size in (('eligibility', 600), ('participation_mode', 300), ('prizes_and_benefits', 450)):
                if r.get(field):
                    r[field] = r[field][:size]
            records.append(r)
        return {'request': state.request, 'conditions': session.conditions.model_dump(), 'conditions_set': state.conditions_set,
                'records': records, 'searched': state.searched, 'detail_attempts': state.detail_attempts,
                'candidates': [{k: r.get(k) for k in ('id', 'status', 'needs_confirmation', 'excluded_reasons', 'score', 'score_breakdown')} for r in rank(state.candidates, session.conditions) if r['id'] in shortlist_ids],
                'total_collected': len(state.records), 'model_shortlist_limit': 24,
                'min_recommendation_score': self.settings.min_recommendation_score, 'min_relevance': self.settings.min_relevance,
                'prepared': state.prepared, 'errors': state.errors, 'previous_turns': session.history[-2:],
                'target_results': self.settings.target_results, 'today_kst': str(self.settings.today or today_kst()),
                'iteration': state.iteration, 'remaining_iterations': self.settings.max_iterations - state.iteration + 1, 'mode': sources.mode}
