"""Hand-authored parser inputs and clean-checkout offline contract."""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from agent.harness import Harness, ROOT
from agent.models import MockModel
from collectors.linkareer import LinkareerCollector
from collectors.campuspick import CampuspickCollector
from collectors.allforyoung import AllforyoungCollector
from schemas.runtime import Settings
from tools.offline import offline_path


class PublicDataTests(unittest.TestCase):
    def test_synthetic_parsers(self):
        with tempfile.TemporaryDirectory() as temp:
            state = {'props': {'pageProps': {'activityItems': [{'url': 'https://linkareer.com/activity/1', 'name': '가상 AI 공모전'}],
                '__APOLLO_STATE__': {'Activity:1': {'organizationName': '가상기관', 'recruitCloseAt': 1798729200000}}}}}
            body = '<script id="__NEXT_DATA__">' + json.dumps(state) + '</script>'
            row = LinkareerCollector(temp).parse_list(body)[0]
            self.assertEqual(row.title, '가상 AI 공모전')
            self.assertEqual(row.recruitment_end_date, '2027-01-01')
            campus = CampuspickCollector(temp).parse_list('<a href="/contest/view?id=1"><h3>가상 해커톤</h3><p>가상기관</p></a>')[0]
            self.assertEqual(campus.organization, '가상기관')
            payload = {'success': True, 'data': [{'id': 1, 'title': '가상 공모전', 'tags': []}]}
            young = AllforyoungCollector(temp).parse_list(payload)[0]
            self.assertIsNone(young.eligibility)

    def test_clean_checkout_uses_samples_without_network(self):
        with tempfile.TemporaryDirectory() as temp:
            public_root = Path(temp)
            import shutil
            shutil.copytree(ROOT / 'sample_data', public_root / 'sample_data')
            with patch('requests.sessions.Session.get', side_effect=AssertionError('offline network')):
                result = Harness(MockModel(), root=public_root, output=public_root / 'runs', settings=Settings(today=date(2026, 11, 30))).run('상금이 있고 2주 이상 남은 공모전')
            self.assertEqual(result['metrics']['collected'], 30)
            self.assertGreater(len(result['recommendations']), 0)
            self.assertTrue(all(r['source_url'].startswith('https://example.test/') for r in result['recommendations']))
            self.assertTrue(all(s['range'] == '교육용 합성 예제' for s in result['sources'].values()))
            self.assertEqual(offline_path(public_root, 'linkareer').parent.name, 'sample_data')


if __name__ == '__main__':
    unittest.main()
