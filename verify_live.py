"""Optional bounded live adapter smoke check, never a real LLM test."""
import json
from pathlib import Path
from agent.harness import Harness, ROOT
from schemas.runtime import Conditions, Decision, Settings


class LiveProbe:
    label = 'scripted live smoke check (not LLM)'
    def decide(self, o, budget):
        if not o['conditions_set']:
            return Decision(name='set_conditions', arguments={'conditions': Conditions().model_dump()})
        if not o['searched']:
            return Decision(name='search_contests', arguments={'sites': ['linkareer', 'campuspick', 'allforyoung'], 'limit': 2})
        for site in ('linkareer', 'campuspick'):
            rows = [r for r in o['records'] if r['source'] == site]
            if rows and not any(r['id'] in o['detail_attempts'] for r in rows):
                return Decision(name='get_contest_detail', arguments={'contest_id': rows[0]['id']})
        return Decision(name='finish', arguments={})


def main():
    result = Harness(LiveProbe(), settings=Settings(max_seconds=100)).run('실시간 소스 어댑터 제한 검증', mode='live')
    report = {k: result[k] for k in ('run_id', 'mode', 'model', 'sources', 'errors', 'metrics', 'finish_reason')}
    report['real_llm_tested'] = False
    report['offline_fallback'] = False
    path = ROOT / 'docs' / 'validation' / 'live-smoke.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
