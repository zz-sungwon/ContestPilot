import json
import tempfile
import unittest
from types import SimpleNamespace
from agent.harness import ROOT
from agent.state import Session, RunState
from guardrails.budget import Budget
from schemas.contest import Contest
from schemas.runtime import Settings, Details
from tools.expanded import collect_expanded
from tools.registry import Registry, Sources


def html(page):
    state = {'props': {'pageProps': {'__APOLLO_STATE__': {'ROOT_QUERY': {
        'activities(' + json.dumps({'pagination': {'page': page}}) + ')': {}}}}}}
    return '<script id="__NEXT_DATA__" type="application/json">' + json.dumps(state) + '</script>'


class FakeCollector:
    name = 'linkareer'
    list_url = 'https://linkareer.com/list/contest'
    def __init__(self, repeated=False, wrong_page=False):
        self.calls = []
        self.repeated, self.wrong_page = repeated, wrong_page
        self.http = SimpleNamespace(request=self.request)
    def collect_list(self, limit):
        self.list_html = html(1)
    def parse_list(self, body, limit=10):
        from tools.expanded import page_number
        page = 1 if self.repeated else page_number(body)
        return [Contest('linkareer', f'https://linkareer.com/activity/{page*100+i}', title=f'공모전 {page}-{i}') for i in range(min(20, limit))]
    def request(self, url, purpose):
        self.calls.append(url)
        page = int(url.rsplit('=', 1)[-1])
        return SimpleNamespace(text=html(1 if self.wrong_page else page))


class ExpandedTests(unittest.TestCase):
    def test_keyword_aliases_and_ai_word_boundary(self):
        from workflows.contests import contains_term
        from desktop_app.core import Profile
        self.assertTrue(contains_term('헤커톤', 'AI 해커톤 모집'))
        self.assertTrue(contains_term('해커톤', 'Public Data Hackathon'))
        self.assertTrue(contains_term('ai', '인공지능 아이디어 경진대회'))
        self.assertTrue(contains_term('공공데이터', '공공 데이터 활용 공모전'))
        self.assertFalse(contains_term('AI', 'Contact email organizer'))
        profile = Profile(major='컴퓨터공학과', interests=['ai', '헤커톤', '공공 데이터'])
        self.assertEqual(profile.conditions().preferences, ['컴퓨터공학', 'AI', '해커톤', '공공데이터'])

    def test_five_verified_pages_collect_100_without_changing_collectors(self):
        collector = FakeCollector()
        records, coverage = collect_expanded(collector, Settings())
        self.assertEqual(len(records), 100)
        self.assertEqual(len(collector.calls), 4)
        self.assertEqual(coverage['pages'], 5)

    def test_unconfirmed_or_repeated_pages_stop(self):
        records, coverage = collect_expanded(FakeCollector(wrong_page=True), Settings())
        self.assertEqual(len(records), 20)
        self.assertEqual(coverage['stop_reason'], 'pagination_not_confirmed')
        records, coverage = collect_expanded(FakeCollector(repeated=True), Settings())
        self.assertEqual(len(records), 20)
        self.assertEqual(coverage['stop_reason'], 'no_new_records')

    def test_source_detail_budget_is_greater_than_poc_three(self):
        self.assertEqual(Settings().max_details_per_source, 12)
        self.assertLess(Settings().list_pages + Settings().max_details_per_source + 3, 25)

    def test_batch_detail_preserves_records_and_enforces_input_bound(self):
        with tempfile.TemporaryDirectory() as temp:
            sources = Sources(ROOT, 'offline', temp, Budget(Settings()))
            for site in ('linkareer', 'campuspick'):
                sources.search(site, 100, '')
            records = [dict(r, id=r['source_url']) for rows in sources.cache.values() for r in rows if r['detail_status'] == 'success']
            state = RunState(request='AI 공모전', records={r['id']: r for r in records})
            registry = Registry(sources, Session(), state, None)
            result = registry.execute('get_contest_details', {'contest_ids': [r['id'] for r in records]})
            self.assertTrue(result.ok)
            self.assertEqual(result.data['returned_count'], 6)
            self.assertEqual(len(state.detail_attempts), 6)
            with self.assertRaises(ValueError):
                Details(contest_ids=['id'] * 13)
