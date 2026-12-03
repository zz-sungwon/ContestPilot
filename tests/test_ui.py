"""Execute the actual Streamlit page, submit a chat and a follow-up."""
import unittest
from pathlib import Path
from streamlit.testing.v1 import AppTest


class UITests(unittest.TestCase):
    def test_chat_followup_and_mode_reset(self):
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run(timeout=30)
        self.assertEqual(len(app.exception), 0)
        app.chat_input[0].set_value('상금이 있고 마감일까지 2주 이상 남은 공모전').run(timeout=30)
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(len(app.chat_message), 2)
        self.assertEqual(app.session_state['session'].conditions.min_days, 14)
        self.assertTrue(all(r['status'] == 'eligible' and r['score'] >= 60 for r in app.session_state['session'].recommendations))
        self.assertEqual(len(app.json), 0)
        self.assertFalse(app.sidebar.checkbox[0].value)
        app.chat_input[0].set_value('앞에서 추천한 공모전 중 혼자 참가 가능한 것만 다시 보여줘').run(timeout=30)
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(len(app.chat_message), 4)
        self.assertTrue(app.session_state['session'].conditions.individual)
        self.assertTrue(app.session_state['session'].conditions.cash_prize)
        app.sidebar.radio[0].set_value('실시간 조회').run(timeout=30)
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(len(app.chat_message), 0)
        self.assertEqual(app.session_state['session'].records, {})

    def test_compact_results_show_only_title_and_schedule(self):
        import json
        root = Path(__file__).resolve().parents[1]
        from tools.offline import offline_path
        row = json.loads(offline_path(root, 'campuspick').read_text(encoding='utf-8'))['records'][0]
        row.update(status='eligible', score=90, score_breakdown={'relevance': 50}, needs_confirmation=[], remaining_days=30)
        result = {'recommendations': [row], 'conditions': {}, 'mode': 'offline', 'as_of_kst': '2026-11-30', 'finish_reason': 'sufficient_results'}
        app = AppTest.from_file(str(root / 'app.py')).run(timeout=30)
        app.session_state['messages'] = [{'role': 'assistant', 'result': result}]
        app.run(timeout=30)
        self.assertEqual(len(app.exception), 0)
        table = next(m.value for m in app.markdown if '<table' in m.value)
        self.assertIn(row['title'], table)
        self.assertIn(row['recruitment_end_date'], table)
        self.assertNotIn('적합도', table)
        self.assertNotIn('주최기관', table)
        self.assertEqual(len(app.json), 0)
        self.assertEqual(len(app.expander), 0)


if __name__ == '__main__':
    unittest.main()
