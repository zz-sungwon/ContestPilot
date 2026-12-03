"""Bounded real network verification of expanded collection, no LLM calls."""
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from agent.harness import ROOT, load_settings
from guardrails.budget import Budget
from tools.registry import Sources
from workflows.contests import contains_term


def main():
    run_id = 'expanded-' + uuid.uuid4().hex
    output = ROOT / 'runs' / run_id
    settings = load_settings()
    sources = Sources(ROOT, 'live', output, Budget(settings))
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda site: sources.search(site, 100, ''), ['linkareer', 'campuspick', 'allforyoung']))
    keywords = ('해커톤', '공공데이터', 'AI')
    def inspect(result):
        records = sorted(result['records'], key=lambda row: sum(contains_term(k, row.get('title') or '') for k in keywords), reverse=True)
        return [sources.detail(row) for row in records[:4]]
    with ThreadPoolExecutor(max_workers=2) as pool:
        details = list(pool.map(inspect, [r for r in results if r['status'] == 'success']))
    report = {'run_id': run_id, 'mode': 'live', 'llm_calls': 0,
              'sources': [{k: v for k, v in r.items() if k != 'records'} for r in results],
              'total_list_records': sum(len(r['records']) for r in results),
              'keyword_title_matches': sum(any(contains_term(k, row.get('title') or '') for k in keywords) for r in results for row in r['records']),
              'detail_attempts': sum(len(group) for group in details),
              'detail_successes': sum(d['status'] == 'success' for group in details for d in group),
              'http_requests_by_source': {site: len(c.http.events) for site, c in sources.collectors.items()},
              'original_http_ceiling_preserved': all(c.http.max_requests == 25 and len(c.http.events) <= 25 for c in sources.collectors.values())}
    (ROOT / 'docs/validation/expanded-live.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
