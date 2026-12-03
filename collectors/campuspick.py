from collectors.common import BaseCollector, CollectionError, embedded_json, soup, extract_text_fields
from schemas.contest import Contest
from urllib.parse import urljoin
from urllib.parse import urlsplit


class CampuspickCollector(BaseCollector):
    name = 'campuspick'
    hosts = ['www.campuspick.com']
    list_url = 'https://www.campuspick.com/contest'
    terms_url = 'https://www.campuspick.com/page/serviceagreement'

    def parse_list(self, html, limit=10):
        records, seen = [], set()
        for link in soup(html).select('a[href^="/contest/view?id="]'):
            url = urljoin(self.list_url, link['href'])
            if url in seen:
                continue
            seen.add(url)
            title, organization = link.find('h3'), link.find('p')
            if not title:
                continue
            item = Contest(self.name, url, title=title.get_text(' ', strip=True),
                           organization=organization.get_text(' ', strip=True) if organization else None)
            item.evidence['list'] = {'url': self.list_url, 'selector': 'a[href^="/contest/view?id="] > h3,p'}
            records.append(item)
            if len(records) == limit:
                break
        return records

    def collect_list(self, limit):
        self.list_html = self.http.request(self.list_url, 'list').text
        state = embedded_json(self.list_html, '__INITIAL_STATE__')
        self.checks['anonymous'] = {'isLogged': state.get('isLogged')}
        self.checks['api'] = {'host_in_public_state': state.get('apiServerUrl'), 'endpoint_verified': False}
        return self.parse_list(self.list_html, limit)

    def parse_detail(self, item, html):
        state = embedded_json(html, '__INITIAL_STATE__')
        activity = state.get('activity')
        if not activity or str(activity.get('id')) != item.source_url.rsplit('=', 1)[-1]:
            raise CollectionError('missing matching activity in public state')
        item.title = activity.get('title') or item.title
        item.organization = activity.get('company') or item.organization
        item.recruitment_start_date = activity.get('start_date') or None
        item.recruitment_end_date = activity.get('end_date') or None
        website = activity.get('website') or None
        if website and urlsplit(website).netloc.lower() in ('forms.gle', 'docs.google.com', 'pf.kakao.com'):
            item.application_url = website
            item.official_website_url = None
        else:
            item.official_website_url = website
        item.description = activity.get('description') or None
        # Codes are preserved in evidence; no guessed category labels or benefit meanings.
        item.evidence['detail'] = {'url': item.source_url, 'path': '__INITIAL_STATE__.activity',
            'category_ids': state.get('categories'),
            'prize_top_raw': activity.get('prize_top'), 'prize_benefit_raw': activity.get('prize_benefit'),
            'company2_raw': activity.get('company2'), 'company3_raw': activity.get('company3'),
            'website_raw': website,
            'note': 'Numeric category/prize enums are not decoded without a verified mapping.'}
        extract_text_fields(item)

    def collect_detail(self, item):
        self.parse_detail(item, self.http.request(item.source_url, 'detail').text)

    def check_features(self):
        self.checks['search_and_category'] = {'status': 'client_code_evidence_only',
            'observed_events': ['apply_contest_filter(keyword,sort,category_ids,scrap_only)', 'search_contest(keyword)'],
            'live_filter_verified': False}
        self.checks['pagination'] = {'status': 'not_verified', 'reason': 'Initial HTML provides 24 links; incremental loading endpoint not established.'}
