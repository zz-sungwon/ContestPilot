"""Native Windows calendar and tray entry point; no browser/server required."""
import argparse
import calendar
import json
import os
import queue
import threading
import tkinter as tk
import webbrowser
from datetime import date, datetime
from pathlib import Path
from tkinter import ttk, messagebox
from urllib.parse import urlsplit
from PIL import Image, ImageDraw, ImageTk
from desktop_app.core import (Profile, Store, in_period, identity, new_recommendations, failure_message, focus_month,
                              due_reminders, next_refresh, refresh)
from desktop_app.windows import load_key, save_key, set_autostart, single_instance
from workflows.contests import KST, today_kst

TEAL = '#087f8c'
BG = '#f4f7fb'
INK = '#172b43'
MUTED = '#6b7c91'
APP_VERSION = '0.4.1'


def icon_image():
    image = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((3, 7, 61, 61), radius=12, fill=TEAL)
    draw.rounded_rectangle((9, 21, 55, 55), radius=4, fill='white')
    draw.line((19, 3, 19, 15), fill=INK, width=5)
    draw.line((45, 3, 45, 15), fill=INK, width=5)
    for x, y in ((20, 31), (34, 31), (20, 44), (34, 44), (46, 44)):
        draw.ellipse((x-3, y-3, x+3, y+3), fill=TEAL)
    return image


class Desktop:
    def __init__(self, root, store, background=False):
        self.root, self.store = root, store
        self.profile = store.profile()
        self.saved = store.load('calendar.json', {})
        self.rows = self.saved.get('recommendations', [])
        self.last_checked = self.saved.get('last_checked')
        self.notified = set(store.load('notified.json', []))
        self.reminded = set(store.load('reminded.json', []))
        self.events = queue.Queue()
        self.busy, self.preview, self.closing = False, False, False
        self.generation = 0
        self.tray, self.tray_ready, self.hidden_notice = None, False, False
        self.selected_day = None
        self.dialog = None
        self.connection_dialog = None
        today = today_kst()
        self.year, self.month = focus_month(self.rows, today)
        self.key = load_key(store.root, 'gemini') or os.getenv('GEMINI_API_KEY') or os.getenv('GOOGLE_API_KEY', '')
        if self.key:
            os.environ['GEMINI_API_KEY'] = self.key
        root.title(f'ContestPilot · 나의 공모전 캘린더 v{APP_VERSION}')
        root.geometry('1160x790')
        root.minsize(980, 710)
        root.configure(bg=BG)
        self.icon = ImageTk.PhotoImage(icon_image())
        root.iconphoto(True, self.icon)
        root.protocol('WM_DELETE_WINDOW', self.hide)
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('.', font=('맑은 고딕', 10))
        style.configure('TButton', padding=(12, 8))
        style.configure('Accent.TButton', background=TEAL, foreground='white')
        style.map('Accent.TButton', background=[('active', '#056674')])
        style.configure('Treeview', rowheight=38, background='white', fieldbackground='white', borderwidth=0)
        style.configure('Treeview.Heading', font=('맑은 고딕', 10), background='#edf3f8', padding=10)
        self.build()
        self.render()
        self.start_tray()
        root.after(200, self.pump)
        root.after(1000, self.tick)
        root.after(1200, lambda: self.check() if self.profile.enabled else None)
        if background:
            root.after(1800, self.hide)

    def label(self, parent, text='', size=10, bold=False, **kwargs):
        return tk.Label(parent, text=text, font=('맑은 고딕', size, 'bold' if bold else 'normal'),
                        bg=kwargs.pop('bg', 'white'), fg=kwargs.pop('fg', INK), **kwargs)

    def build(self):
        sidebar = tk.Frame(self.root, bg='white', width=245, padx=22, pady=25)
        sidebar.pack(side='left', fill='y')
        sidebar.pack_propagate(False)
        self.label(sidebar, 'ContestPilot', 20, True, fg=TEAL).pack(anchor='w')
        self.label(sidebar, '나의 다음 도전, 달력에서', 10, fg=MUTED).pack(anchor='w', pady=(3, 28))
        self.profile_label = self.label(sidebar, '', 11, justify='left', wraplength=200)
        self.profile_label.pack(anchor='w', pady=(0, 16))
        ttk.Button(sidebar, text='내 프로필 · 알림 설정', command=self.settings).pack(fill='x')
        self.connection_button = ttk.Button(sidebar, text='Gemini 키 등록', command=self.connection_settings)
        self.connection_button.pack(fill='x', pady=(10, 12))
        self.pause_button = ttk.Button(sidebar, text='자동 확인 일시 정지', command=self.pause)
        self.pause_button.pack(fill='x')
        self.label(sidebar, '백그라운드 확인', 10, True).pack(anchor='w', pady=(30, 8))
        self.schedule_label = self.label(sidebar, '', 9, fg=MUTED, justify='left', wraplength=200)
        self.schedule_label.pack(anchor='w')
        self.status = tk.StringVar(value='프로필을 설정하면 추천을 시작합니다.')
        self.label(sidebar, '', 10, fg=TEAL, textvariable=self.status, justify='left', wraplength=200).pack(anchor='w', pady=20)
        bottom = tk.Frame(sidebar, bg='white')
        bottom.pack(side='bottom', fill='x')
        self.label(bottom, '창을 닫아도 숨겨진 아이콘에서\n계속 실행됩니다.', 9, fg=MUTED, justify='left').pack(anchor='w', pady=8)
        ttk.Button(bottom, text='앱 완전히 종료', command=self.quit).pack(fill='x')
        main = tk.Frame(self.root, bg=BG, padx=25, pady=22)
        main.pack(fill='both', expand=True)
        header = tk.Frame(main, bg=BG)
        header.pack(fill='x', pady=(0, 8))
        self.label(header, '공모전 마감 달력', 21, True, bg=BG).pack(side='left')
        ttk.Button(header, text='오늘', command=self.today).pack(side='right')
        self.mode_label = self.label(main, '실시간 공고 · 내 프로필 기준', 10, fg=MUTED, bg=BG)
        self.mode_label.pack(anchor='w', pady=(0, 15))
        monthbar = tk.Frame(main, bg=BG)
        monthbar.pack(fill='x', pady=(0, 10))
        ttk.Button(monthbar, text='‹', width=3, command=lambda: self.shift(-1)).pack(side='left')
        self.month_label = self.label(monthbar, '', 16, True, bg=BG)
        self.month_label.pack(side='left', padx=18)
        ttk.Button(monthbar, text='›', width=3, command=lambda: self.shift(1)).pack(side='left')
        ttk.Button(monthbar, text='이번 달 전체', command=self.clear_day).pack(side='right')
        self.grid = tk.Frame(main, bg='#dfe7ef')
        self.grid.pack(fill='both', expand=True)
        listbar = tk.Frame(main, bg=BG)
        listbar.pack(fill='x', pady=(16, 5))
        self.list_label = self.label(listbar, '추천 일정', 12, True, bg=BG)
        self.list_label.pack(side='left')
        self.label(listbar, '더블클릭하면 원본 공고를 엽니다', 9, fg=MUTED, bg=BG).pack(side='right')
        self.table = ttk.Treeview(main, columns=('title', 'deadline'), show='headings', height=4, selectmode='browse')
        self.table.heading('title', text='공모전')
        self.table.heading('deadline', text='마감일')
        self.table.column('title', width=490, minwidth=280)
        self.table.column('deadline', width=170, minwidth=150, stretch=False)
        self.table.pack(fill='x')
        self.table.bind('<Double-1>', self.open_announcement)
        self.empty_label = self.label(main, '', 10, fg=MUTED, bg=BG)
        self.empty_label.pack(anchor='w', pady=(8, 0))

    def active_rows(self):
        # min_days is a discovery condition; already-added calendar events remain
        # visible until their deadline, allowing D-7/3/1 reminders.
        from_profile = self.profile.model_copy(update={'min_days': 0})
        return in_period(self.rows, from_profile)

    def render(self):
        p = self.profile
        self.connection_button.configure(text='Gemini 연결 · 등록됨' if self.key else 'Gemini 키 등록')
        self.profile_label.configure(text=f'{p.major or "전공을 설정해 주세요"}\n' + (', '.join(p.interests) or '관심 분야 미설정') + f'\n준비 기간 {p.min_days}일 이상')
        self.pause_button.configure(text='자동 확인 일시 정지' if p.enabled else '자동 확인 다시 시작')
        scheduled = next_refresh(self.last_checked, p.interval_hours)
        self.schedule_label.configure(text=f'{p.interval_hours}시간마다 확인 · ' + ('켜짐' if p.enabled else '일시 정지') +
            ('\n마지막 확인 ' + datetime.fromisoformat(self.last_checked).astimezone(KST).strftime('%m/%d %H:%M') if self.last_checked else '\n아직 확인하지 않았습니다') +
            ('\n다음 확인 ' + scheduled.strftime('%m/%d %H:%M') if p.enabled and self.key and self.last_checked else ''))
        self.month_label.configure(text=f'{self.year}년 {self.month}월')
        scanned = self.saved.get('checked_records', 0)
        normal = f'최근 목록 {scanned}건 확인 · 내 프로필 기준' if scanned else '실시간 공고 · 내 프로필 기준'
        self.mode_label.configure(text='미리보기 · 2026-11-30 저장 공고 / 새 알림 없음' if self.preview else normal)
        for widget in self.grid.winfo_children():
            widget.destroy()
        for index, day in enumerate(('월', '화', '수', '목', '금', '토', '일')):
            self.grid.columnconfigure(index, weight=1, uniform='days')
            self.label(self.grid, day, 10, fg='#d66767' if index == 6 else MUTED, bg=BG).grid(row=0, column=index, sticky='nsew', pady=7)
        weeks = calendar.Calendar(firstweekday=0).monthdatescalendar(self.year, self.month)
        rows = self.active_rows()
        for week_index, week in enumerate(weeks, start=1):
            self.grid.rowconfigure(week_index, weight=1, uniform='weeks')
            for column, day in enumerate(week):
                matched = [r for r in rows if r.get('recruitment_end_date') == day.isoformat()]
                current = day.month == self.month
                bg = '#e3f3f4' if day == self.selected_day else 'white' if current else '#f8fafc'
                frame = tk.Frame(self.grid, bg=bg, padx=7, pady=4)
                frame.grid(row=week_index, column=column, sticky='nsew', padx=1, pady=1)
                number = self.label(frame, str(day.day), 11, bold=day == today_kst(), bg=bg,
                                    fg=TEAL if day == today_kst() else INK if current else '#b5c0cc')
                number.pack(anchor='w')
                widgets = [frame, number]
                if matched:
                    badge = self.label(frame, f'● 마감 {len(matched)}건', 9, bg=bg, fg=TEAL)
                    badge.pack(anchor='w', pady=(4, 0))
                    widgets.append(badge)
                for widget in widgets:
                    widget.bind('<Button-1>', lambda event, d=day: self.select_day(d))
        self.table.delete(*self.table.get_children())
        self.visible = {}
        for row in sorted(rows, key=lambda r: r['recruitment_end_date']):
            day = date.fromisoformat(row['recruitment_end_date'])
            if (self.selected_day and day != self.selected_day) or (not self.selected_day and (day.year, day.month) != (self.year, self.month)):
                continue
            days = (day - today_kst()).days
            tag = '오늘 마감' if days == 0 else f'D-{days}'
            item = self.table.insert('', 'end', values=(row['title'], f'{day:%Y.%m.%d}  {tag}'))
            self.visible[item] = row
        count = len(self.visible)
        self.list_label.configure(text=(f'{self.selected_day:%m월 %d일} 마감' if self.selected_day else '이번 달 추천 일정') + f' · {count}건')
        self.empty_label.configure(text='' if count else '이 날짜에 등록된 추천 공모전이 없습니다. 다른 달을 확인하거나 프로필을 설정해 보세요.')

    def today(self):
        self.year, self.month = today_kst().year, today_kst().month
        self.selected_day = None
        self.render()

    def shift(self, amount):
        total = self.year * 12 + self.month - 1 + amount
        self.year, month = divmod(total, 12)
        self.month = month + 1
        self.selected_day = None
        self.render()

    def select_day(self, day):
        self.selected_day = day
        self.year, self.month = day.year, day.month
        self.render()

    def clear_day(self):
        self.selected_day = None
        self.render()

    def open_announcement(self, event=None):
        selection = self.table.selection()
        if selection and selection[0] in self.visible:
            url = self.visible[selection[0]]['source_url']
            if urlsplit(url).scheme in ('http', 'https'):
                webbrowser.open(url)

    def settings(self):
        if self.dialog and self.dialog.winfo_exists():
            self.dialog.lift()
            return
        dialog = self.dialog = tk.Toplevel(self.root)
        dialog.title('ContestPilot · 내 프로필 설정')
        dialog.geometry('580x570')
        dialog.resizable(False, False)
        dialog.configure(bg='white')
        dialog.transient(self.root)
        form = tk.Frame(dialog, bg='white', padx=26, pady=20)
        form.pack(fill='both', expand=True)
        self.label(form, '한 번 설정하면, 알아서 찾아드려요', 17, True).pack(anchor='w', pady=(0, 15))
        fields = {}
        values = [('major', '전공', self.profile.major), ('interests', '관심 분야 (쉼표로 구분)', ', '.join(self.profile.interests)),
                  ('min_days', '새 추천에 필요한 최소 준비 기간 (일)', str(self.profile.min_days)),
                  ('interval_hours', '자동 확인 간격 (시간, 1~168)', str(self.profile.interval_hours))]
        for name, title, value in values:
            self.label(form, title, 9, fg=MUTED).pack(anchor='w', pady=(5, 2))
            var = fields[name] = tk.StringVar(value=value)
            ttk.Entry(form, textvariable=var).pack(fill='x', ipady=3)
        toggles = {}
        for name, title in [('individual', '개인 참가가 가능한 공모전만'), ('cash_prize', '현금 상금이 확인된 공모전만'),
                            ('notifications', '새 추천과 마감 7·3·1일 전 알림'), ('autostart', 'Windows 로그인 시 자동 실행')]:
            var = toggles[name] = tk.BooleanVar(value=getattr(self.profile, name))
            ttk.Checkbutton(form, text=title, variable=var).pack(anchor='w', pady=3)
        self.label(form, 'Gemini 키는 별도 연결 설정에 보관되어 계속 사용됩니다.', 9, fg=MUTED).pack(anchor='w', pady=12)

        def save():
            try:
                p = Profile(major=fields['major'].get().strip(),
                            interests=[x.strip() for x in fields['interests'].get().split(',') if x.strip()],
                            min_days=int(fields['min_days'].get()), interval_hours=int(fields['interval_hours'].get()),
                            gemini_model=self.profile.gemini_model,
                            **{name: var.get() for name, var in toggles.items()}, enabled=True)
                if not p.major and not p.interests:
                    raise ValueError('전공 또는 관심 분야를 입력해 주세요')
                self.apply_profile(p)
                dialog.destroy()
            except (ValueError, OSError) as exc:
                messagebox.showerror('설정을 확인해 주세요', str(exc), parent=dialog)

        ttk.Button(form, text='저장하고 추천 시작', style='Accent.TButton', command=save).pack(fill='x', pady=(10, 0))
        dialog.grab_set()

    def apply_profile(self, profile):
        """Profile changes never read, clear, or overwrite the stored API key."""
        if profile.autostart != self.profile.autostart:
            set_autostart(profile.autostart)
        self.store.save_profile(profile)
        self.profile = profile
        self.generation += 1
        self.preview = False
        self.last_checked = None
        self.rows = []
        self.saved = {'recommendations': [], 'last_checked': None}
        self.store.save('calendar.json', self.saved)
        self.render()
        self.check(manual=True)

    def save_connection(self, new_key, model):
        profile = Profile.model_validate({**self.profile.model_dump(), 'gemini_model': model.strip()})
        key = new_key.strip()
        if not key and not self.key:
            raise ValueError('Gemini API 키를 입력해 주세요')
        if key:
            save_key(self.store.root, key, 'gemini')
            self.key = key
        os.environ['GEMINI_API_KEY'] = self.key
        self.store.save_profile(profile)
        self.profile = profile
        self.generation += 1
        self.last_checked = None
        self.render()
        self.status.set('등록된 키를 계속 사용합니다. 프로필을 저장하면 자동으로 추천을 확인합니다.')
        self.check(manual=True)

    def connection_settings(self):
        if self.connection_dialog and self.connection_dialog.winfo_exists():
            self.connection_dialog.lift()
            return
        dialog = self.connection_dialog = tk.Toplevel(self.root)
        dialog.title('ContestPilot · Gemini 연결')
        dialog.geometry('560x390')
        dialog.resizable(False, False)
        dialog.configure(bg='white')
        dialog.transient(self.root)
        form = tk.Frame(dialog, bg='white', padx=26, pady=22)
        form.pack(fill='both', expand=True)
        self.label(form, 'Gemini 연결', 18, True).pack(anchor='w')
        self.label(form, '키 등록 완료 · 재입력하지 않아도 됩니다.' if self.key else '키를 한 번 등록하면 계속 사용할 수 있습니다.', 10, fg=TEAL).pack(anchor='w', pady=(8, 18))
        self.label(form, 'Gemini 모델', 9, fg=MUTED).pack(anchor='w')
        model = tk.StringVar(value=self.profile.gemini_model)
        ttk.Entry(form, textvariable=model).pack(fill='x', ipady=3, pady=(3, 12))
        key_frame = tk.Frame(form, bg='white')
        new_key = tk.StringVar()
        self.label(key_frame, '새 Gemini API 키', 9, fg=MUTED).pack(anchor='w')
        ttk.Entry(key_frame, textvariable=new_key, show='●').pack(fill='x', ipady=3, pady=3)
        if self.key:
            def reveal():
                key_frame.pack(fill='x', before=note)
                change_button.pack_forget()
            change_button = ttk.Button(form, text='키 변경', command=reveal)
            change_button.pack(anchor='w')
        else:
            key_frame.pack(fill='x')
        note = self.label(form, '키는 이 Windows 계정에 암호화해 보관합니다.\n프로필 수정이나 앱 업데이트로 없어지지 않습니다.', 9, fg=MUTED, justify='left')
        note.pack(anchor='w', pady=12)
        def save():
            try:
                self.save_connection(new_key.get(), model.get())
                dialog.destroy()
            except (ValueError, OSError) as exc:
                messagebox.showerror('연결 설정을 확인해 주세요', str(exc), parent=dialog)
        ttk.Button(form, text='저장', style='Accent.TButton', command=save).pack(fill='x', pady=8)
        dialog.grab_set()

    def check(self, manual=False):
        if self.busy:
            if manual:
                self.status.set('추천 확인 중입니다. 잠시 기다려 주세요.')
            return
        if not self.profile.major and not self.profile.interests:
            if manual:
                self.settings()
            return
        if not self.key:
            self.status.set('프로필은 저장됐습니다.\n설정에 API 키를 넣으면 자동 추천을 시작합니다.')
            return
        self.busy = True
        self.preview = False
        self.rows = self.saved.get('recommendations', [])
        self.status.set('내 조건에 맞는 공모전을 확인하고 있습니다…')
        profile, generation = self.profile.model_copy(deep=True), self.generation
        def work():
            try:
                result = refresh(profile, self.store)
                self.events.put(('result', generation, result))
            except Exception as exc:
                self.events.put(('error', generation, type(exc).__name__))
        threading.Thread(target=work, daemon=True, name='ContestPilot-refresh').start()

    def apply_result(self, result):
        previous_count = len(self.rows)
        self.last_checked = datetime.now(KST).isoformat()
        failed = result['finish_reason'] == 'model_or_validation_error' or not any(s.get('status') == 'success' for s in result.get('sources', {}).values())
        if failed:
            self.status.set(failure_message(result) + '\n이전 일정은 유지됩니다.')
        else:
            # Keep previously discovered good events until deadline, so prepare-period
            # filtering does not erase an event just before its reminder becomes due.
            merged = {identity(r): r for r in self.active_rows()}
            for row in result['recommendations']:
                merged[identity(row)] = row
            self.rows = list(merged.values())
            if not previous_count and self.rows:
                self.year, self.month = focus_month(self.rows)
                self.selected_day = None
            fresh = new_recommendations(result['recommendations'], self.notified)
            if self.profile.enabled and self.profile.notifications and fresh and self.notify('새 공모전 추천', f'{fresh[0]["title"][:95]}' + (f' 외 {len(fresh)-1}건' if len(fresh) > 1 else '')):
                self.notified.update(identity(r) for r in fresh)
                self.store.save('notified.json', sorted(self.notified)[-2000:])
            self.status.set(f'{self.profile.min_days}일 이상 준비 가능한 새 추천 {len(result["recommendations"])}건을 달력에 담았습니다.' if result['recommendations'] else f'현재 조회한 공고 중 준비 기간 {self.profile.min_days}일 이상 조건에 맞는 새 추천이 없습니다.')
        scanned = sum(v.get('scanned_count', 0) for v in result.get('sources', {}).values())
        self.saved = {'recommendations': self.rows, 'last_checked': self.last_checked,
                      'checked_records': scanned or self.saved.get('checked_records', 0)}
        self.store.save('calendar.json', self.saved)
        self.render()

    def tick(self):
        if self.closing:
            return
        now = datetime.now(KST)
        if self.profile.enabled and not self.busy and self.key and now >= next_refresh(self.last_checked, self.profile.interval_hours, now):
            self.check()
        if self.profile.enabled and self.profile.notifications and not self.preview:
            for row, days, token in due_reminders(self.active_rows(), self.reminded):
                if self.notify(f'공모전 마감 D-{days}', row['title'][:120]):
                    self.reminded.add(token)
                    self.store.save('reminded.json', sorted(self.reminded)[-2000:])
        self.root.after(60000, self.tick)

    def pump(self):
        if self.closing:
            return
        try:
            while True:
                kind, generation, payload = self.events.get_nowait()
                if kind == 'show':
                    self.show()
                elif kind == 'quit':
                    self.quit()
                    return
                elif kind == 'check':
                    self.check(manual=True)
                elif kind == 'tray_ready':
                    self.tray_ready = True
                elif kind == 'tray_error':
                    self.tray_ready = False
                    self.status.set('숨겨진 아이콘을 만들지 못했습니다. 창을 최소화해서 사용해 주세요.')
                elif kind in ('result', 'error'):
                    self.busy = False
                    if generation != self.generation:
                        self.check(manual=True)
                    elif kind == 'result':
                        self.apply_result(payload)
                    else:
                        self.last_checked = datetime.now(KST).isoformat()
                        self.status.set('추천 확인에 실패했습니다. 설정과 인터넷 연결을 확인해 주세요.')
        except queue.Empty:
            pass
        self.root.after(200, self.pump)

    def pause(self):
        self.profile.enabled = not self.profile.enabled
        self.store.save_profile(self.profile)
        self.status.set('자동 확인을 다시 시작합니다.' if self.profile.enabled else '자동 확인과 알림을 일시 정지했습니다.')
        self.render()

    def start_tray(self):
        def run():
            try:
                import pystray
                menu = pystray.Menu(pystray.MenuItem('달력 열기', lambda: self.events.put(('show', 0, None)), default=True),
                                    pystray.MenuItem('완전히 종료', lambda: self.events.put(('quit', 0, None))))
                self.tray = pystray.Icon('ContestPilot', icon_image(), 'ContestPilot · 공모전 마감 달력', menu)
                def ready(icon):
                    icon.visible = True
                    self.events.put(('tray_ready', 0, None))
                self.tray.run(setup=ready)
            except Exception:
                self.events.put(('tray_error', 0, None))
        threading.Thread(target=run, daemon=True, name='ContestPilot-tray').start()

    def notify(self, title, message):
        if not self.tray_ready or not self.tray:
            return False
        try:
            self.tray.notify(message, title)
            return True
        except Exception:
            return False

    def hide(self):
        if self.tray_ready:
            self.root.withdraw()
            if not self.hidden_notice:
                self.notify('ContestPilot 실행 중', '숨겨진 아이콘에서 달력을 다시 열 수 있습니다.')
                self.hidden_notice = True
        else:
            self.root.iconify()

    def show(self):
        self.root.deiconify()
        self.root.lift()

    def demo(self):
        if self.busy:
            return
        from agent.harness import ROOT
        from schemas.runtime import Conditions
        from workflows.contests import deduplicate, filter_records, rank
        rows = []
        for site in ('linkareer', 'allforyoung', 'campuspick'):
            from tools.offline import offline_path
            path = offline_path(ROOT, site)
            if path.exists():
                rows += [dict(r, id=r['source_url']) for r in json.loads(path.read_text(encoding='utf-8'))['records'] if r.get('detail_status') == 'success']
        from workflows.contests import select_recommendations
        from agent.harness import load_settings
        records = filter_records(deduplicate(rows)['records'], Conditions(min_days=0))['records']
        self.rows = select_recommendations(rank(records, Conditions()), Conditions(), load_settings())
        self.preview = True
        if self.rows:
            first = min(date.fromisoformat(r['recruitment_end_date']) for r in self.rows)
            self.year, self.month = first.year, first.month
        self.selected_day = None
        synthetic = any(r.get('evidence', {}).get('synthetic') for r in self.rows)
        self.status.set(('교육용 합성 예제입니다. 실제 공고가 아닙니다.' if synthetic else '저장된 실제 공고 미리보기입니다.') + '\n프로필 추천·새 알림은 실행하지 않습니다.')
        self.render()

    def quit(self):
        self.closing = True
        if self.tray:
            self.tray.stop()
        self.root.destroy()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--background', action='store_true')
    parser.add_argument('--data-dir', type=Path)
    parser.add_argument('--self-test', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = tk.Tk()
    store = Store(args.data_dir)
    lock = single_instance(store.root)
    if lock is None:
        messagebox.showinfo('ContestPilot', '이미 실행 중입니다. 작업표시줄의 숨겨진 아이콘에서 달력을 열어 주세요.', parent=root)
        root.destroy()
        return
    try:
        app = Desktop(root, store, args.background)
        if args.self_test:
            def verify_packaged():
                report = {'calendar_window': False, 'settings_window': False, 'demo_loaded': False, 'tray': app.tray_ready}
                try:
                    report['calendar_window'] = root.winfo_exists() == 1
                    app.settings()
                    root.update_idletasks()
                    report['settings_window'] = app.dialog.winfo_exists() == 1
                    def label_texts(widget):
                        texts = []
                        for child in widget.winfo_children():
                            if isinstance(child, tk.Label):
                                texts.append(child.cget('text'))
                            texts.extend(label_texts(child))
                        return texts
                    labels = '\n'.join(label_texts(app.dialog))
                    report['profile_has_no_key_input'] = 'Gemini API 키' not in labels
                    report['manual_refresh_removed'] = not hasattr(app, 'refresh_button')
                    report['deadline_range_removed'] = '마감일 범위' not in labels
                    app.dialog.destroy()
                    app.connection_settings()
                    root.update_idletasks()
                    connection_labels = '\n'.join(label_texts(app.connection_dialog))
                    report['gemini_key_setting'] = 'Gemini API 키' in connection_labels
                    app.connection_dialog.destroy()
                    app.demo()
                    root.update_idletasks()
                    report['demo_loaded'] = bool(app.rows)
                    report['demo_count'] = len(app.rows)
                    report['passed'] = all(report[k] for k in ('calendar_window', 'settings_window', 'demo_loaded', 'tray', 'gemini_key_setting', 'deadline_range_removed', 'profile_has_no_key_input', 'manual_refresh_removed'))
                except Exception as exc:
                    report['error'] = type(exc).__name__
                    report['passed'] = False
                store.save('self-test.json', report)
                app.quit()
            root.after(2500, verify_packaged)
        root.mainloop()
    finally:
        lock.close()


if __name__ == '__main__':
    main()
