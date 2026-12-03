"""Bounded, anonymous, robots-aware HTTP transport. Never bypass restrictions."""
import hashlib
import json
import time
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

USER_AGENT = 'ContestDataPoC/0.1 (user-directed feasibility test; max 10 records)'


class CollectionError(Exception):
    pass


class AccessRestricted(CollectionError):
    pass


def soup(text):
    return BeautifulSoup(text, 'html.parser')


def text_html(text):
    return soup(text).get_text('\n', strip=True) or None


def extract_text_fields(item):
    """Conservative verbatim extraction. Never infer a yes/no eligibility rule."""
    lines = (item.description or '').splitlines()
    headings = {'접수기간', '공모주제', '참가자격', '지원자격', '응모자격', '참가대상', '참가대상및자격',
                '참가방법', '공모분량', '참여기업및단체', '문의', '공모일정', '주요일정',
                '응모대상', '응모형식', '시상내역', '시상규모', '시상혜택', '수상특전',
                '접수방법', '유의사항', '신청방법', '공모분야', '공모기간'}
    normalized = lambda line: re.sub(r'[^가-힣]', '', line)
    def section(pattern):
        for index, line in enumerate(lines):
            if not re.search(pattern, re.sub(r'\s', '', line)):
                continue
            result = [line]
            # A labelled inline value is already complete.
            if re.search(r'[:：]', line):
                return '\n'.join(result)
            for following in lines[index + 1:]:
                if normalized(following) in headings or re.match(r'^\s*[▶●■]', following):
                    break
                result.append(following)
            return '\n'.join(result).strip() or None
        return None
    eligibility = section(r'참가자격|지원자격|응모자격|참가대상|응모대상')
    item.eligibility = '\n'.join(dict.fromkeys(filter(None, [item.eligibility, eligibility]))) or None
    item.participation_mode = '\n'.join(line for line in lines if
        ('개인' in line and '팀' in line) or re.search(r'팀당\s*참가인원|개인\s*참가|팀\s*참가|팀\s*참여', line)) or None
    prizes = section(r'^\W*(?:시상내역|시상규모|시상혜택|수상특전)')
    if not prizes:
        prizes = '\n'.join(line for line in lines if re.search(r'(?:상금|시상|현금|상품권).*\d|(?:대상|우수상|장려상|참가상).*\d', line)) or None
    if prizes:
        item.prizes_and_benefits = '\n'.join(filter(None, [item.prizes_and_benefits, prizes]))
    for field, label in [('host', '주최'), ('organizer', '주관')]:
        for line in lines:
            match = re.match(r'^\W*' + label + r'\s*[:：]\s*(.+)$', line)
            if match:
                setattr(item, field, match.group(1).strip())
                break
    item.evidence['text_extraction'] = 'Verbatim labelled sections/lines only; no inference; consult description for complete rules.'


def embedded_json(html, element_id):
    element = soup(html).find('script', id=element_id)
    if element is None:
        raise CollectionError(f'missing JSON script: {element_id}')
    try:
        return json.loads(element.string or element.get_text())
    except (TypeError, ValueError) as error:
        raise CollectionError(f'invalid JSON script: {element_id}') from error


class HttpClient:
    def __init__(self, name, root, hosts, max_requests=25, retries=1, interval=1.5):
        self.name, self.root, self.hosts = name, Path(root), set(hosts)
        self.max_requests, self.retries, self.interval = max_requests, retries, interval
        self.session = requests.Session()
        self.session.headers['User-Agent'] = USER_AGENT
        self.events, self.robots, self.last_request = [], {}, {}
        (self.root / 'logs').mkdir(parents=True, exist_ok=True)
        (self.root / 'evidence' / name).mkdir(parents=True, exist_ok=True)

    def log(self, event):
        event = {'time': datetime.now(timezone.utc).isoformat(), 'site': self.name, **event}
        with (self.root / 'logs' / f'{self.name}.jsonl').open('a', encoding='utf-8') as file:
            file.write(json.dumps(event, ensure_ascii=False) + '\n')

    def request(self, url, purpose='data', check_robots=True):
        host = urlsplit(url).netloc
        if urlsplit(url).scheme != 'https' or host not in self.hosts:
            raise CollectionError(f'URL outside allowed HTTPS hosts: {url}')
        if check_robots:
            self.ensure_robots(url)
            policy = self.robots[host]
            if not policy.can_fetch(USER_AGENT, url):
                self.log({'event': 'robots_denied', 'url': url, 'purpose': purpose})
                raise AccessRestricted('robots.txt disallows URL')
        for attempt in range(self.retries + 1):
            if len(self.events) >= self.max_requests:
                raise CollectionError('request budget exhausted')
            delay = max(self.interval, self.robots.get(host).crawl_delay(USER_AGENT) or 0) if host in self.robots else self.interval
            time.sleep(max(0, delay - (time.monotonic() - self.last_request.get(host, 0))))
            started = time.perf_counter()
            event = {'url': url, 'purpose': purpose, 'attempt': attempt + 1, 'status': None}
            response = None
            try:
                # Redirects are surfaced, never automatically followed across hosts/policies.
                response = self.session.get(url, timeout=(5, 20), allow_redirects=False)
                response.encoding = 'utf-8'
                event['status'] = response.status_code
                event['bytes'] = len(response.content)
                digest = hashlib.sha256(url.encode()).hexdigest()[:16]
                suffix = '.json' if 'json' in response.headers.get('Content-Type', '') else '.txt'
                artifact = Path('evidence') / self.name / (digest + suffix)
                (self.root / artifact).write_text(response.text, encoding='utf-8')
                event['artifact'] = artifact.as_posix()
                event['sha256'] = hashlib.sha256(response.content).hexdigest()
                event['outcome'] = 'success' if response.ok else 'http_error'
            except requests.RequestException as error:
                event.update(outcome='transport_error', error=str(error))
            finally:
                event['elapsed_ms'] = round((time.perf_counter() - started) * 1000, 2)
                self.last_request[host] = time.monotonic()
                self.events.append(event)
                self.log({'event': 'request', **event})
            if response is None:
                if attempt < self.retries:
                    continue
                raise CollectionError(event['error'])
            if response.status_code in (401, 403, 429):
                raise AccessRestricted(f'HTTP {response.status_code}; no retry or browser/API bypass')
            if 300 <= response.status_code < 400:
                raise CollectionError(f'redirect requires review: {response.status_code} {response.headers.get("Location")}')
            if response.status_code in (502, 503, 504) and attempt < self.retries:
                continue
            if response.status_code >= 400:
                raise CollectionError(f'HTTP {response.status_code}')
            if 'html' in response.headers.get('Content-Type', ''):
                visible = soup(response.text).get_text(' ', strip=True).lower()
                if any(marker in visible for marker in ('verify you are human', 'access denied', 'just a moment...', '보안 문자를 입력')):
                    raise AccessRestricted('challenge/access denial page; stopped')
            return response
        raise CollectionError('no response')

    def ensure_robots(self, url):
        host = urlsplit(url).netloc
        if host in self.robots:
            return
        robot_url = urljoin(url, '/robots.txt')
        parser = RobotFileParser(robot_url)
        try:
            response = self.request(robot_url, 'robots', check_robots=False)
            parser.parse(response.text.splitlines())
        except AccessRestricted:
            raise
        except CollectionError as error:
            if str(error) != 'HTTP 404':
                raise CollectionError(f'robots unavailable; fail closed: {error}') from error
            parser.parse([])  # RFC: an unavailable (404) robots file imposes no rules.
        self.robots[host] = parser
        self.log({'event': 'robots_checked', 'url': robot_url,
                  'user_agent': USER_AGENT, 'gptbot_allowed': parser.can_fetch('GPTBot', url),
                  'collector_allowed': parser.can_fetch(USER_AGENT, url)})

    def json(self, url, purpose='data'):
        try:
            return self.request(url, purpose).json()
        except requests.exceptions.JSONDecodeError as error:
            raise CollectionError('invalid JSON response') from error


class BaseCollector:
    name = ''
    hosts = []
    list_url = ''
    terms_url = ''

    def __init__(self, root, **kwargs):
        self.http = HttpClient(self.name, root, self.hosts, **kwargs)
        self.checks = {}

    def check_terms(self):
        if not self.terms_url:
            return
        try:
            response = self.http.request(self.terms_url, 'terms')
            self.checks['terms'] = {'status': 'retrieved', 'url': self.terms_url,
                                    'text_length': len(text_html(response.text) or '')}
            if self.name == 'allforyoung' and '데이터베이스의 전부 또는 일부를 복제' in (text_html(response.text) or ''):
                self.checks['terms']['collection_hold'] = True
                self.checks['terms']['reason'] = 'Approval required by source terms for copying/transmitting database subsets. No further collection in future live runs.'
        except CollectionError as error:
            self.checks['terms'] = {'status': 'unavailable', 'url': self.terms_url, 'reason': str(error)}
            if self.name == 'allforyoung':
                self.checks['terms'].update(collection_hold=True,
                    reason='Source copying restriction was confirmed on 2026-11-30; unavailable terms do not remove the hold.')

    def run(self, limit=10, detail_limit=3, features=True):
        if not 1 <= limit <= 10 or not 0 <= detail_limit <= 3:
            raise ValueError('limit 1..10, detail_limit 0..3')
        self.check_terms()
        records = []
        if self.checks.get('terms', {}).get('collection_hold'):
            self.checks['list'] = {'status': 'policy_hold', 'count': 0}
            self.http.log({'event': 'policy_hold', 'reason': self.checks['terms']['reason']})
            return {'site': self.name, 'list_url': self.list_url, 'checks': self.checks,
                    'metrics': {'list_collected': 0, 'detail_planned': detail_limit, 'detail_attempted': 0,
                                'detail_succeeded': 0, 'request_count': len(self.http.events),
                                'http_2xx_count': sum(200 <= (e['status'] or 0) < 300 for e in self.http.events),
                                'average_response_ms': round(sum(e['elapsed_ms'] for e in self.http.events) / len(self.http.events), 2) if self.http.events else None},
                    'records': [], 'requests': self.http.events}
        try:
            records = self.collect_list(limit)
            self.checks['list'] = {'status': 'success' if records else 'empty', 'count': len(records)}
        except (CollectionError, KeyError, TypeError, ValueError) as error:
            self.checks['list'] = {'status': 'failed', 'reason': str(error), 'count': 0}
            self.http.log({'event': 'list_result', 'status': 'failed', 'reason': str(error)})
        # A bounded test of distinct announcements is not a retry of a denied URL.
        # No alternative host, login, browser or API is tried after denial.
        candidates = sorted(records, key=lambda item: '공모전' not in (item.title or ''))[:detail_limit]
        for item in candidates:
            try:
                self.collect_detail(item)
                item.detail_status = 'success' if item.description else 'parse_failed'
            except AccessRestricted as error:
                item.detail_status = 'access_restricted'
                item.evidence['detail_error'] = str(error)
            except (CollectionError, KeyError, TypeError, ValueError) as error:
                item.detail_status = 'failed'
                item.evidence['detail_error'] = str(error)
            self.http.log({'event': 'detail_result', 'url': item.source_url, 'status': item.detail_status})
        if features:
            try:
                self.check_features()
            except CollectionError as error:
                self.checks['features_error'] = str(error)
        attempts = [item for item in records if item.detail_status != 'not_tested']
        events = self.http.events
        return {'site': self.name, 'list_url': self.list_url, 'checks': self.checks,
                'metrics': {'list_collected': len(records), 'detail_planned': detail_limit,
                            'detail_attempted': len(attempts),
                            'detail_succeeded': sum(item.detail_status == 'success' for item in attempts),
                            'request_count': len(events),
                            'http_2xx_count': sum(200 <= (event['status'] or 0) < 300 for event in events),
                            'average_response_ms': round(sum(event['elapsed_ms'] for event in events) / len(events), 2) if events else None},
                'records': [item.to_dict() for item in records], 'requests': events}

    def check_features(self):
        self.checks['features'] = {'status': 'not_verified'}
