from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode

from collectors.common import BaseCollector, CollectionError, embedded_json, soup, text_html, extract_text_fields
from schemas.contest import Contest


class LinkareerCollector(BaseCollector):
    name = 'linkareer'
    hosts = ['linkareer.com']
    list_url = 'https://linkareer.com/list/contest'
    terms_url = 'https://linkareer.com/terms'

    def parse_list(self, html, limit=10):
        data = embedded_json(html, '__NEXT_DATA__')['props']['pageProps']
        cache = data.get('__APOLLO_STATE__', {})
        records = []
        for entry in data.get('activityItems', [])[:limit]:
            activity_id = entry['url'].rsplit('/', 1)[-1]
            original = cache.get(f'Activity:{activity_id}', {})
            item = Contest(self.name, entry['url'], title=entry.get('name'),
                           organization=original.get('organizationName'))
            close = original.get('recruitCloseAt')
            if isinstance(close, (int, float)):
                item.recruitment_end_date = datetime.fromtimestamp(close / 1000, timezone(timedelta(hours=9))).date().isoformat()
                item.evidence['recruitment_end_date'] = {'path': f'__NEXT_DATA__.props.pageProps.__APOLLO_STATE__.Activity:{activity_id}.recruitCloseAt', 'raw_epoch_ms': close, 'timezone': '+09:00'}
            item.evidence['list'] = {'url': self.list_url, 'path': f'__NEXT_DATA__.props.pageProps.activityItems / Activity:{activity_id}'}
            records.append(item)
        return records

    def collect_list(self, limit):
        self.list_html = self.http.request(self.list_url, 'list').text
        return self.parse_list(self.list_html, limit)

    def parse_detail(self, item, html):
        cache = embedded_json(html, '__NEXT_DATA__')['props']['pageProps'].get('__APOLLO_STATE__', {})
        original = cache.get('Activity:' + item.source_url.rsplit('/', 1)[-1])
        if not original:
            raise CollectionError('missing matching Activity entity')
        names = lambda key: [cache.get(ref.get('__ref'), {}).get('name') for ref in original.get(key, []) if cache.get(ref.get('__ref'), {}).get('name')]
        item.organization = original.get('organizationName') or item.organization
        item.categories = names('categories') or None
        for field, key in [('recruitment_start_date', 'recruitStartAt'), ('recruitment_end_date', 'recruitCloseAt')]:
            value = original.get(key)
            if isinstance(value, (int, float)):
                setattr(item, field, datetime.fromtimestamp(value / 1000, timezone(timedelta(hours=9))).date().isoformat())
        item.official_website_url = original.get('homepageURL') or None
        apply = original.get('applyDetail')
        item.application_url = apply if isinstance(apply, str) and apply.startswith(('https://', 'http://')) else None
        text_ref = original.get('detailText') or {}
        item.description = text_html(cache.get(text_ref.get('__ref'), {}).get('text', ''))
        item.eligibility = '\n'.join(names('targets')) or None
        benefit_parts = names('benefits')
        reward = original.get('tenThousandUnitOfReward')
        if isinstance(reward, (int, float)) and reward > 0:
            benefit_parts.insert(0, f'{reward:g}만 원')
        item.prizes_and_benefits = '\n'.join(benefit_parts) or None
        extract_text_fields(item)
        item.evidence['detail'] = {'url': item.source_url, 'path': '__NEXT_DATA__.props.pageProps.__APOLLO_STATE__.Activity:' + original['id'],
            'reward_raw': reward, 'reward_unit': '만원', 'date_timezone': '+09:00',
            'description_ref': text_ref.get('__ref'), 'additional_eligibility_text': 'See description for any restrictions beyond source targets metadata.'}

    def collect_detail(self, item):
        self.parse_detail(item, self.http.request(item.source_url, 'detail').text)

    def check_features(self):
        before = self.parse_list(self.list_html)
        url = self.list_url + '?' + urlencode({'page': 2})
        html = self.http.request(url, 'pagination_probe').text
        data = embedded_json(html, '__NEXT_DATA__')
        root = data['props']['pageProps'].get('__APOLLO_STATE__', {}).get('ROOT_QUERY', {})
        after = self.parse_list(html)
        self.checks['pagination'] = {'url': url, 'query_keys': [key for key in root if key.startswith('activities(')],
            'changed': [x.source_url for x in before] != [x.source_url for x in after],
            'note': 'query must be reflected in embedded GraphQL pagination to establish support'}
        self.checks['search_and_category'] = {'status': 'not_verified', 'reason': 'No stable URL parameter or public API contract verified; no guessed endpoint called.'}
