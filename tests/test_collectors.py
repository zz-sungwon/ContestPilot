import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from collectors.common import AccessRestricted, CollectionError, HttpClient
from collectors.linkareer import LinkareerCollector
from collectors.campuspick import CampuspickCollector
from collectors.allforyoung import AllforyoungCollector, content_lines

FIXTURES = Path(__file__).parent / 'fixtures'
requires_capture = unittest.skipUnless(FIXTURES.is_dir(), '비공개 원본 캡처 없음; 합성 파서 검사는 test_public_data에서 실행')


def response(status=200, body='ok', content_type='text/plain'):
    result = requests.Response()
    result.status_code = status
    result._content = body.encode('utf-8')
    result.headers['Content-Type'] = content_type
    result.encoding = 'utf-8'
    return result


class ParserTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def payload(self, name):
        return json.loads((FIXTURES / name).read_text(encoding='utf-8'))

    @requires_capture
    def test_linkareer_limit_and_epoch_timezone(self):
        records = LinkareerCollector(self.temp.name).parse_list((FIXTURES / 'linkareer.html').read_text(encoding='utf-8'), 3)
        self.assertEqual(len(records), 3)
        self.assertEqual(records[0].title, '[할아버지] 제2회 가장 4적인 공모전')
        self.assertEqual(records[0].recruitment_end_date, '2026-12-31')
        self.assertIsNone(records[0].description)

    @requires_capture
    def test_campuspick_precise_card_fields(self):
        records = CampuspickCollector(self.temp.name).parse_list((FIXTURES / 'campuspick.html').read_text(encoding='utf-8'))
        self.assertEqual(len(records), 10)
        self.assertEqual(records[0].organization, 'DB김준기문화재단')
        self.assertNotIn('DB김준기문화재단', records[0].title)
        self.assertIsNone(records[0].recruitment_end_date)

    @requires_capture
    def test_linkareer_full_detail_uses_matching_cache_entity(self):
        collector = LinkareerCollector(self.temp.name)
        item = collector.parse_list((FIXTURES / 'linkareer.html').read_text(encoding='utf-8'))[0]
        collector.parse_detail(item, (FIXTURES / 'linkareer_detail_0.html').read_text(encoding='utf-8'))
        self.assertEqual(item.official_website_url, 'https://gajang4.com')
        self.assertEqual(item.categories, ['캐릭터/만화/게임'])
        self.assertEqual(item.recruitment_start_date, '2026-12-01')
        self.assertEqual(item.eligibility, '대상 제한 없음')
        self.assertIn('상장 수여', item.prizes_and_benefits)
        self.assertNotIn('합격자소서', item.description)

    @requires_capture
    def test_campuspick_full_detail_works_with_empty_app_dom(self):
        collector = CampuspickCollector(self.temp.name)
        item = collector.parse_list((FIXTURES / 'campuspick.html').read_text(encoding='utf-8'))[0]
        collector.parse_detail(item, (FIXTURES / 'campuspick_detail_0.html').read_text(encoding='utf-8'))
        self.assertIn('국내 및 해외 대학생', item.eligibility)
        self.assertIn('개인(1명) 또는 팀(2인 1팀)', item.participation_mode)
        self.assertIn('대상 500만원', item.prizes_and_benefits)
        self.assertEqual(item.official_website_url, 'https://www.dbifc.co.kr/')
        self.assertEqual(item.recruitment_end_date, '2027-02-28')
        self.assertIsNone(item.categories)
        self.assertEqual(item.evidence['detail']['category_ids'], [101, 107])

    @requires_capture
    def test_allforyoung_details_do_not_invent_website_or_roles(self):
        collector = AllforyoungCollector(self.temp.name)
        item = collector.parse_list(self.payload('allforyoung_list.json'))[1]
        collector.parse_detail(item, self.payload('allforyoung_90946.json')['data'])
        self.assertIn('대학(전문대 포함)', item.eligibility)
        self.assertEqual(item.participation_mode, '팀당 참가인원은 최소 1명 ~ 최대 4명까지로 제한')
        self.assertIsNone(item.prizes_and_benefits)
        self.assertIsNone(item.official_website_url)
        self.assertIsNone(item.host)
        self.assertIsNone(item.organizer)
        self.assertEqual(item.application_url, 'https://www.kpr.co.kr/praward/apply.php')

    @requires_capture
    def test_official_link_and_missing_eligibility(self):
        collector = AllforyoungCollector(self.temp.name)
        item = collector.parse_list(self.payload('allforyoung_list.json'))[3]
        collector.parse_detail(item, self.payload('allforyoung_90906.json')['data'])
        self.assertEqual(item.official_website_url, 'http://gajang4.com')
        self.assertIsNone(item.eligibility)
        self.assertIn('총 상금 100만 원', item.prizes_and_benefits)

    def test_policy_hold_prevents_further_collection(self):
        collector = AllforyoungCollector(self.temp.name)
        with patch.object(collector.http, 'request', return_value=response(200, '<p>데이터베이스의 전부 또는 일부를 복제</p>')) as get:
            with patch.object(collector, 'collect_list') as collect_list:
                result = collector.run()
                self.assertEqual(result['checks']['list']['status'], 'policy_hold')
                self.assertEqual(get.call_count, 1)
                collect_list.assert_not_called()

    @requires_capture
    def test_form_is_application_not_official_website(self):
        collector = CampuspickCollector(self.temp.name)
        item = collector.parse_list((FIXTURES / 'campuspick.html').read_text(encoding='utf-8'))[1]
        collector.parse_detail(item, (FIXTURES / 'campuspick_detail_1.html').read_text(encoding='utf-8'))
        self.assertIsNone(item.official_website_url)
        self.assertEqual(item.application_url, 'https://forms.gle/wQNRfvmXeXqnT66f9')

    def test_editor_json_fallback_preserves_text(self):
        self.assertEqual(content_lines({'content': {'type': 'doc', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': '원문'}]}]}}), '원문')

    @requires_capture
    def test_schema_consistent_and_null_serialization(self):
        a = LinkareerCollector(self.temp.name).parse_list((FIXTURES / 'linkareer.html').read_text(encoding='utf-8'))[0].to_dict()
        b = AllforyoungCollector(self.temp.name).parse_list(self.payload('allforyoung_list.json'))[0].to_dict()
        self.assertEqual(set(a), set(b))
        self.assertIn('"eligibility": null', json.dumps(a))


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.client = HttpClient('test', self.temp.name, ['example.test'], interval=0)

    def test_403_no_retry(self):
        with patch.object(self.client.session, 'get', return_value=response(403)) as get:
            with self.assertRaises(AccessRestricted):
                self.client.request('https://example.test/detail', check_robots=False)
            self.assertEqual(get.call_count, 1)

    def test_timeout_has_bounded_retry_and_logs(self):
        with patch.object(self.client.session, 'get', side_effect=requests.Timeout('timeout')) as get:
            with self.assertRaises(CollectionError):
                self.client.request('https://example.test/detail', check_robots=False)
            self.assertEqual(get.call_count, 2)
            self.assertEqual(len(self.client.events), 2)

    def test_budget_includes_retries(self):
        self.client.max_requests = 1
        with patch.object(self.client.session, 'get', return_value=response(503)) as get:
            with self.assertRaisesRegex(CollectionError, 'budget'):
                self.client.request('https://example.test/detail', check_robots=False)
            self.assertEqual(get.call_count, 1)

    def test_robots_disallow_prevents_target_request(self):
        with patch.object(self.client.session, 'get', return_value=response(200, 'User-agent: *\nDisallow: /detail')) as get:
            with self.assertRaises(AccessRestricted):
                self.client.request('https://example.test/detail')
            self.assertEqual(get.call_count, 1)

    def test_robots_network_failure_fails_closed(self):
        with patch.object(self.client.session, 'get', side_effect=requests.Timeout('no robots')) as get:
            with self.assertRaisesRegex(CollectionError, 'fail closed'):
                self.client.request('https://example.test/detail')
            self.assertEqual(get.call_count, 2)

    def test_redirect_is_not_followed(self):
        with patch.object(self.client.session, 'get', return_value=response(302)) as get:
            with self.assertRaisesRegex(CollectionError, 'redirect'):
                self.client.request('https://example.test/detail', check_robots=False)
            self.assertFalse(get.call_args.kwargs['allow_redirects'])

    def test_challenge_with_200_is_not_success(self):
        with patch.object(self.client.session, 'get', return_value=response(200, '<h1>Verify you are human</h1>', 'text/html')):
            with self.assertRaises(AccessRestricted):
                self.client.request('https://example.test/detail', check_robots=False)


if __name__ == '__main__':
    unittest.main()
