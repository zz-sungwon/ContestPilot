"""Bounded pagination using original parsers and their robots-aware transport."""
import json
from collectors.common import embedded_json, AccessRestricted


def page_number(html):
    root = embedded_json(html, '__NEXT_DATA__')['props']['pageProps'].get('__APOLLO_STATE__', {}).get('ROOT_QUERY', {})
    for key in root:
        if key.startswith('activities(') and key.endswith(')'):
            try:
                value = json.loads(key[len('activities('):-1])
                number = value.get('pagination', {}).get('page')
                if isinstance(number, int):
                    return number
            except (ValueError, TypeError):
                pass
    return None


def collect_expanded(collector, settings):
    # Do not change the PoC collector or raise its 25-request transport ceiling.
    collector.collect_list(10)
    records = collector.parse_list(collector.list_html, settings.max_source_records)
    pages, stop = 1, 'initial_page_only'
    if collector.name == 'linkareer':
        seen = {r.source_url for r in records}
        for page in range(2, settings.list_pages + 1):
            if len(records) >= settings.max_source_records:
                stop = 'record_limit'
                break
            try:
                html = collector.http.request(collector.list_url + f'?page={page}', 'list_page').text
                if page_number(html) != page:
                    stop = 'pagination_not_confirmed'
                    break
                batch = collector.parse_list(html, settings.max_source_records)
            except AccessRestricted:
                # Keep already collected public records, but no further requests.
                stop = 'access_restricted'
                break
            except Exception as exc:
                stop = 'page_failed_' + type(exc).__name__
                break
            fresh = [r for r in batch if r.source_url not in seen]
            pages += 1
            if not fresh:
                stop = 'no_new_records'
                break
            records.extend(fresh)
            seen.update(r.source_url for r in fresh)
            stop = 'page_limit'
    return records[:settings.max_source_records], {'pages': pages, 'scanned_count': min(len(records), settings.max_source_records), 'stop_reason': stop}
