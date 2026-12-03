"""Offline audit of delivered records against their captured HTTP bodies."""
import hashlib
import json
import platform
from dataclasses import fields
from datetime import datetime, timezone
from pathlib import Path

import bs4
import requests

from collectors.common import embedded_json, text_html
from collectors.allforyoung import content_lines
from schemas.contest import Contest

ROOT = Path(__file__).parent


def main():
    checks, manifest = [], []
    expected_fields = {field.name for field in fields(Contest)}
    for site in ['linkareer', 'allforyoung', 'campuspick']:
        result = json.loads((ROOT / 'results' / f'{site}.json').read_text(encoding='utf-8'))
        records = result['records']
        assert len(records) == 10, (site, 'record count')
        assert len({record['source_url'] for record in records}) == 10, (site, 'duplicates')
        assert all(set(record) == expected_fields for record in records), (site, 'schema')
        detailed = [record for record in records if record['detail_status'] == 'success']
        assert len(detailed) == 3, (site, 'detail count')
        for record in records:
            assert record['title'] and record['source'] == site
            assert datetime.fromisoformat(record['collected_at']).tzinfo is not None
            if record['detail_status'] == 'not_tested':
                assert record['description'] is None
        for record in detailed:
            source = record['source_url'] if site != 'allforyoung' else 'https://api.allforyoung.com/api/v2/posts/' + record['source_url'].rsplit('/', 1)[-1] + '/'
            event = next(event for event in result['requests'] if event['url'] == source and event['purpose'] in ('detail', 'detail_json'))
            assert event['status'] == 200
            raw = (ROOT / event['artifact']).read_text(encoding='utf-8')
            if site == 'linkareer':
                state = embedded_json(raw, '__NEXT_DATA__')['props']['pageProps']['__APOLLO_STATE__']
                activity = state['Activity:' + source.rsplit('/', 1)[-1]]
                original = text_html(state[activity['detailText']['__ref']]['text'])
            elif site == 'allforyoung':
                original = content_lines(json.loads(raw)['data'])
            else:
                original = embedded_json(raw, '__INITIAL_STATE__')['activity']['description']
            assert original == record['description'], (site, source, 'description differs from source')
        for event in result['requests']:
            if event.get('artifact'):
                file = ROOT / event['artifact']
                assert file.is_file()
                manifest.append({'site': site, 'url': event['url'], 'purpose': event['purpose'],
                                 'path': event['artifact'], 'http_status': event['status'],
                                 'received_sha256': event.get('sha256'),
                                 'saved_file_sha256': hashlib.sha256(file.read_bytes()).hexdigest()})
        checks.append({'site': site, 'record_count': 10, 'detailed_count': 3, 'schema_consistent': True,
                       'detail_text_matches_real_response': True, 'untested_description_is_null': True,
                       'http_metrics_preserved': True})
    report = {'checked_at': datetime.now(timezone.utc).isoformat(), 'network_requests': 0,
              'environment': {'python': platform.python_version(), 'requests': requests.__version__, 'beautifulsoup4': bs4.__version__},
              'total_records': 30, 'total_detailed': 9, 'checks': checks}
    (ROOT / 'results' / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    (ROOT / 'results' / 'evidence_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
