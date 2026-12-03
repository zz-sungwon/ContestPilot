import json
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from desktop_app.core import Profile, Store, ProfileModel, in_period, due_reminders, new_recommendations, next_refresh, focus_month, data_directory, migrate_legacy_data
from desktop_app.windows import protect, save_key, load_key
from schemas.runtime import Decision
from workflows.contests import KST


def row(url='https://example.test/contest', end='2026-12-16'):
    return {'source_url': url, 'title': '공모전', 'recruitment_end_date': end}


class DesktopCoreTests(unittest.TestCase):
    def test_profile_period_and_persistence(self):
        with tempfile.TemporaryDirectory() as temp:
            store = Store(temp)
            profile = Profile(major='컴퓨터공학', interests=['AI'], min_days=14)
            store.save_profile(profile)
            self.assertEqual(store.profile(), profile)
            self.assertNotIn('api_key', (Path(temp) / 'profile.json').read_text(encoding='utf-8'))
            self.assertTrue(store.profile().conditions().student)

    def test_old_deadline_settings_are_ignored_without_losing_profile(self):
        with tempfile.TemporaryDirectory() as temp:
            store = Store(temp)
            store.save('profile.json', {'major': '컴퓨터공학', 'min_days': 21, 'deadline_from': '2026-12-01', 'deadline_to': '2026-12-02'})
            profile = store.profile()
            self.assertEqual(profile.major, '컴퓨터공학')
            self.assertEqual(profile.min_days, 21)
            self.assertNotIn('마감일 범위', profile.request())
            store.save_profile(profile)
            self.assertNotIn('deadline_to', store.load('profile.json', {}))

    def test_period_boundary_and_minimum_preparation(self):
        profile = Profile(min_days=14)
        rows = [row(end='2026-12-15'), row(end='2026-12-16'), row(end='2027-01-01'), row(end='invalid')]
        actual = in_period(rows, profile, date(2026, 12, 2))
        self.assertEqual([r['recruitment_end_date'] for r in actual], ['2026-12-16', '2027-01-01'])
        self.assertEqual(actual[0]['remaining_days'], 14)

    def test_no_repeated_new_recommendation_notifications(self):
        a, b = row(), row('https://example.test/new')
        self.assertEqual(new_recommendations([a, b], [a['source_url']]), [b])

    def test_storage_location_stays_fixed_across_executable_updates(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {'LOCALAPPDATA': temp}):
            self.assertEqual(data_directory(), Path(temp) / 'ContestPilot/user_data')

    def test_migration_preserves_existing_settings_and_key(self):
        with tempfile.TemporaryDirectory() as temp:
            old = Path(temp) / 'old'
            old.mkdir()
            target = Path(temp) / 'shared'
            (old / 'gemini-credentials.bin').write_bytes(b'encrypted-old')
            (old / 'profile.json').write_text('{"major":"test"}', encoding='utf-8')
            self.assertEqual(len(migrate_legacy_data(target, [old])), 2)
            self.assertEqual((target / 'gemini-credentials.bin').read_bytes(), b'encrypted-old')
            (target / 'gemini-credentials.bin').write_bytes(b'encrypted-current')
            migrate_legacy_data(target, [old])
            self.assertEqual((target / 'gemini-credentials.bin').read_bytes(), b'encrypted-current')

    def test_calendar_opens_month_with_recommendations_when_current_month_empty(self):
        today = date(2026, 12, 2)
        self.assertEqual(focus_month([row(end='2027-01-04')], today), (2027, 1))
        self.assertEqual(focus_month([row(end='2027-01-04'), row(end='2026-12-31')], today), (2026, 12))
        self.assertEqual(focus_month([], today), (2026, 12))

    def test_reminder_dates_and_daily_deduplication(self):
        today = date(2026, 12, 2)
        for days in (1, 3, 7):
            r = row(end=(today + timedelta(days=days)).isoformat())
            due = due_reminders([r], set(), today)
            self.assertEqual(due[0][1], days)
            self.assertEqual(due_reminders([r], {due[0][2]}, today), [])
        self.assertEqual(due_reminders([row(end='2026-12-04'), row(end='2026-12-01')], set(), today), [])

    def test_scheduler_resumes_after_sleep_and_respects_interval(self):
        now = datetime(2026, 12, 2, 9, tzinfo=KST)
        self.assertEqual(next_refresh(None, 6, now), now)
        self.assertEqual(next_refresh(now.isoformat(), 6), now + timedelta(hours=6))
        self.assertLess(next_refresh((now-timedelta(days=1)).isoformat(), 6), now)

    def test_saved_conditions_cannot_be_reinterpreted_by_model(self):
        profile = Profile(major='디자인', min_days=21, individual=True)
        class UntrustedModel:
            label = 'test'
            def decide(self, o, b):
                return Decision(name='set_conditions', arguments={'conditions': {}})
        adapter = ProfileModel(UntrustedModel(), profile)
        for condition_set in (False, True):
            decision = adapter.decide({'conditions_set': condition_set}, None)
            self.assertEqual(decision.arguments['conditions']['min_days'], 21)
            self.assertTrue(decision.arguments['conditions']['individual'])

    @unittest.skipUnless(os.name == 'nt', 'Windows DPAPI test')
    def test_api_key_encrypted_at_rest_and_roundtrip(self):
        token = 'test-only-placeholder-not-a-real-api-key'
        with tempfile.TemporaryDirectory() as temp:
            save_key(temp, token)
            data = (Path(temp) / 'credentials.bin').read_bytes()
            self.assertNotIn(token.encode(), data)
            self.assertEqual(load_key(temp), token)

    @unittest.skipUnless(os.name == 'nt', 'Windows DPAPI test')
    def test_gemini_key_does_not_reuse_openai_credentials(self):
        with tempfile.TemporaryDirectory() as temp:
            save_key(temp, 'openai-test-only')
            self.assertEqual(load_key(temp, 'gemini'), '')
            save_key(temp, 'gemini-test-only', 'gemini')
            self.assertEqual(load_key(temp, 'gemini'), 'gemini-test-only')
            self.assertEqual(load_key(temp), 'openai-test-only')


class DesktopWindowTests(unittest.TestCase):
    def test_calendar_profile_and_background_window_lifecycle(self):
        import tkinter as tk
        from desktop import Desktop
        with tempfile.TemporaryDirectory() as temp:
            root = tk.Tk()
            root.withdraw()
            try:
                with patch.object(Desktop, 'start_tray'):
                    app = Desktop(root, Store(temp))
                self.assertIn('공모전', root.title())
                app.settings()
                root.update()
                self.assertTrue(app.dialog.winfo_exists())
                def labels(widget):
                    result = []
                    for child in widget.winfo_children():
                        if isinstance(child, tk.Label):
                            result.append(child.cget('text'))
                        result.extend(labels(child))
                    return result
                texts = '\n'.join(labels(app.dialog))
                self.assertNotIn('Gemini API 키', texts)
                self.assertNotIn('OpenAI', texts)
                self.assertNotIn('마감일 범위', texts)
                app.dialog.destroy()
                app.connection_settings()
                root.update()
                self.assertIn('Gemini API 키', '\n'.join(labels(app.connection_dialog)))
                app.connection_dialog.destroy()
                self.assertFalse(hasattr(app, 'refresh_button'))
                app.tray_ready = True
                app.hide()
                root.update()
                self.assertEqual(root.state(), 'withdrawn')
                app.show()
                root.update()
                self.assertEqual(root.state(), 'normal')
                app.select_day(date(2026, 12, 16))
                self.assertEqual(app.selected_day, date(2026, 12, 16))
                app.shift(1)
                self.assertIsNone(app.selected_day)
                self.assertEqual(app.month, 1)
                self.assertEqual(app.year, 2027)
                app.quit()
            finally:
                try:
                    root.destroy()
                except tk.TclError:
                    pass

    def test_profile_save_and_restart_reuse_key_without_retyping(self):
        import tkinter as tk
        from desktop import Desktop
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {}, clear=False):
            store = Store(temp)
            save_key(temp, 'test-only-persistent-gemini-key', 'gemini')
            before = (Path(temp) / 'gemini-credentials.bin').read_bytes()
            for index in range(2):
                root = tk.Tk()
                root.withdraw()
                try:
                    with patch.object(Desktop, 'start_tray'), patch.object(Desktop, 'check') as check:
                        app = Desktop(root, store)
                        self.assertEqual(app.key, 'test-only-persistent-gemini-key')
                        app.apply_profile(Profile(major='컴퓨터공학', interests=['AI', '해커톤'], min_days=30))
                        check.assert_called_once_with(manual=True)
                        self.assertEqual(load_key(temp, 'gemini'), app.key)
                        self.assertEqual((Path(temp) / 'gemini-credentials.bin').read_bytes(), before)
                        # Saving connection/model without a replacement key is also safe.
                        app.save_connection('', app.profile.gemini_model)
                        self.assertEqual((Path(temp) / 'gemini-credentials.bin').read_bytes(), before)
                        self.assertIn('등록됨', app.connection_button.cget('text'))
                        app.quit()
                finally:
                    try:
                        root.destroy()
                    except tk.TclError:
                        pass
