"""Typed tool registry and adapters around the unchanged PoC collectors."""
import copy
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from schemas.contest import Contest
from schemas.runtime import Search, Detail, Details, Empty, ToolResult
from main import COLLECTORS
from workflows.contests import filter_records, deduplicate, contains_term
from tools.offline import offline_path

CONTRACTS = {
    'search_contests': (Search, 'Search bounded source lists. query uses local filtering, never unverified server parameters.'),
    'get_contest_detail': (Detail, 'Retrieve details for a known contest_id only. Offline details may be unavailable.'),
    'get_contest_details': (Details, 'Retrieve up to 12 selected known IDs in one model action. Independent sources run in parallel; requests within a source stay sequential.'),
    'deduplicate_contests': (Empty, 'Deduplicate current records and flag conflicting source facts.'),
    'filter_contests': (Empty, 'Apply current mandatory conditions; separate excluded and unknown facts.'),
}


class Sources:
    def __init__(self, root, mode, output, budget):
        self.root, self.output, self.mode, self.budget = Path(root), Path(output), mode, budget
        self.collectors = {}
        self.cache = {}
        self.detail_counts = {}
        self.blocked = set()
        self.coverage = {}

    def failure(self, site, exc):
        from collectors.common import AccessRestricted
        collector = self.collectors.get(site)
        events = collector.http.events if collector else []
        transport = bool(events and events[-1].get('outcome') == 'transport_error')
        if isinstance(exc, AccessRestricted):
            self.blocked.add(site)
            return 'access_restricted'
        return 'network_error' if transport else 'failed'

    def collector(self, site):
        if site not in self.collectors:
            self.collectors[site] = COLLECTORS[site](self.output)
            # Preserve original transport restrictions; bound each HTTP wait to run budget.
            client = self.collectors[site].http
            # Keep the same robots product token, but describe the new bound
            # truthfully instead of retaining the original "max 10 records" note.
            client.session.headers['User-Agent'] = (
                f'ContestDataPoC/0.1 (ContestPilot expanded collection; '
                f'max {self.budget.settings.max_source_records} list records; max 25 requests)')
            original_get = client.session.get
            def get(url, **kwargs):
                self.budget.check()
                remaining = max(.001, self.budget.remaining / 2)
                kwargs['timeout'] = (min(5, remaining), min(20, remaining))
                return original_get(url, **kwargs)
            client.session.get = get
        return self.collectors[site]

    def search(self, site, limit, query):
        self.budget.check()
        if self.mode == 'live' and site == 'allforyoung':
            return {'site': site, 'status': 'policy_hold', 'records': [], 'reason': '기존 약관 보류: 오프라인 PoC에서만 사용'}
        if site in self.blocked:
            return {'site': site, 'status': 'access_restricted', 'records': []}
        try:
            if site not in self.cache:
                if self.mode == 'offline':
                    path = offline_path(self.root, site)
                    self.cache[site] = json.loads(path.read_text(encoding='utf-8'))['records']
                else:
                    collector = self.collector(site)
                    collector.check_terms()
                    if collector.checks.get('terms', {}).get('collection_hold'):
                        return {'site': site, 'status': 'policy_hold', 'records': []}
                    from tools.expanded import collect_expanded
                    items, coverage = collect_expanded(collector, self.budget.settings)
                    self.cache[site] = [x.to_dict() for x in items]
                    self.coverage[site] = coverage
                    if coverage['stop_reason'] == 'access_restricted':
                        self.blocked.add(site)
            records = copy.deepcopy(self.cache[site])
            if self.mode == 'offline':
                # Expose only list fields first, exercising information-driven detail calls.
                for row in records:
                    for key in ('description', 'eligibility', 'participation_mode', 'prizes_and_benefits', 'official_website_url', 'application_url', 'host', 'organizer', 'recruitment_start_date', 'categories'):
                        row[key] = None
                    row['detail_status'] = 'not_tested'
                    row['evidence'] = {'list': row.get('evidence', {}).get('list')}
            if query:
                # Interest keywords are alternatives, not one literal comma phrase.
                terms = [q.strip() for q in re.split(r'[,，|]+', query) if q.strip()]
                records = [r for r in records if any(contains_term(q, str(r.get('title') or '') + ' ' + str(r.get('organization') or '')) for q in terms)]
            for row in records:
                row.update(id=row['source_url'], data_mode=self.mode)
            return {'site': site, 'status': 'success' if records else 'empty', 'records': records[:limit], 'search_method': 'local_list_filter',
                    'range': ('교육용 합성 예제' if offline_path(self.root, site).parent.name == 'sample_data' else '보존된 PoC 목록') if self.mode == 'offline' else '검증된 페이지 범위 내 목록',
                    **self.coverage.get(site, {'pages': 1, 'scanned_count': len(self.cache[site])}),
                    'cached': self.mode == 'offline'}
        except Exception as exc:
            # Transport messages can contain URLs, never keys. Do not expose raw exception strings.
            return {'site': site, 'status': self.failure(site, exc), 'records': [], 'reason': type(exc).__name__}

    def detail(self, row):
        site = row['source']
        self.budget.check()
        if self.mode == 'offline':
            data = next((r for r in self.cache.get(site, []) if r['source_url'] == row['source_url']), None)
            if not data or data.get('detail_status') != 'success':
                return {'status': 'unavailable', 'record': row, 'reason': '보존된 PoC 상세 없음; 실시간 전환하지 않음'}
            return {'status': 'success', 'record': dict(copy.deepcopy(data), id=row['id'], data_mode='offline')}
        if site == 'allforyoung' or site in self.blocked:
            return {'status': 'policy_hold', 'record': row}
        if self.detail_counts.get(site, 0) >= self.budget.settings.max_details_per_source:
            return {'status': 'detail_limit', 'record': row}
        self.detail_counts[site] = self.detail_counts.get(site, 0) + 1
        try:
            collector = self.collector(site)
            # Never let the model supply arbitrary URLs or alter immutable source fields.
            item = Contest(**{k: v for k, v in row.items() if k in Contest.__dataclass_fields__})
            collector.collect_detail(item)
            item.detail_status = 'success' if item.description else 'parse_failed'
            return {'status': item.detail_status, 'record': dict(item.to_dict(), id=row['id'], data_mode='live')}
        except Exception as exc:
            return {'status': self.failure(site, exc), 'record': row, 'reason': type(exc).__name__}


class Registry:
    def __init__(self, sources, session, state, today):
        self.sources, self.session, self.state, self.today = sources, session, state, today

    def execute(self, name, arguments):
        if name not in CONTRACTS:
            return ToolResult(ok=False, error='unknown_tool')
        try:
            args = CONTRACTS[name][0].model_validate(arguments)
            data = getattr(self, name)(args)
            return ToolResult(ok=True, data=data)
        except Exception as exc:
            return ToolResult(ok=False, error=type(exc).__name__)

    def search_contests(self, args):
        # Independent sources run in parallel, with isolated collector HTTP budgets.
        sites = list(dict.fromkeys(args.sites))
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(self.sources.search, site, args.limit, args.query) for site in sites]
            results = [f.result() for f in futures]
        for result in results:
            self.state.searched[result['site']] = {k: v for k, v in result.items() if k != 'records'}
            for row in result['records']:
                # Search never downgrades a cached detail record.
                if row['id'] not in self.state.records:
                    self.state.records[row['id']] = row
            if result['status'] not in ('success', 'empty'):
                self.state.errors.append({'site': result['site'], 'status': result['status']})
        self.state.prepared = False
        return {'sources': self.state.searched, 'count': len(self.state.records), 'returned_count': sum(len(r['records']) for r in results)}

    def get_contest_detail(self, args):
        if args.contest_id not in self.state.records:
            raise ValueError('unknown contest_id')
        result = self.sources.detail(self.state.records[args.contest_id])
        self.state.detail_attempts.append(args.contest_id)
        self.state.records[args.contest_id] = result['record']
        if result['status'] != 'success':
            self.state.errors.append({'contest_id': args.contest_id, 'status': result['status']})
        self.state.prepared = False
        return {'status': result['status'], 'contest_id': args.contest_id}

    def deduplicate_contests(self, args):
        data = deduplicate(list(self.state.records.values()))
        self.state.duplicates = data['duplicates']
        self.state.conflicts = data['conflicts']
        return data

    def get_contest_details(self, args):
        ids = list(dict.fromkeys(args.contest_ids))
        if any(key not in self.state.records for key in ids):
            raise ValueError('unknown contest_id')
        groups = {}
        for key in ids:
            row = self.state.records[key]
            groups.setdefault(row['source'], []).append(row)
        def fetch(rows):
            return [(row['id'], self.sources.detail(row)) for row in rows]
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(fetch, rows) for rows in groups.values()]
            results = [entry for future in futures for entry in future.result()]
        for key, result in results:
            self.state.detail_attempts.append(key)
            self.state.records[key] = result['record']
            if result['status'] != 'success':
                self.state.errors.append({'contest_id': key, 'status': result['status']})
        self.state.prepared = False
        return {'results': [{'contest_id': key, 'status': r['status']} for key, r in results],
                'returned_count': sum(r['status'] == 'success' for _, r in results)}

    def filter_contests(self, args):
        data = self.deduplicate_contests(Empty())
        for row in data['records']:
            ids = [row['id']] + [a['id'] for a in row.get('alternate_sources', [])]
            row['conflicts'] = [c for c in data['conflicts'] if any(i in c['ids'] for i in ids)]
        result = filter_records(data['records'], self.session.conditions, self.today)
        self.state.candidates, self.state.excluded = result['records'], result['excluded']
        self.state.prepared = True
        return result
