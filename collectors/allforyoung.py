import re
from urllib.parse import urlencode, urlsplit

from collectors.common import BaseCollector, CollectionError, soup, text_html
from schemas.contest import Contest


API = 'https://api.allforyoung.com/api/v2/posts/'


def validated_data(payload):
    if not isinstance(payload, dict) or payload.get('success') is not True or 'data' not in payload:
        raise CollectionError('unexpected API envelope')
    return payload['data']


def content_lines(data):
    if data.get('content_html'):
        return text_html(data['content_html'])
    def walk(node):
        if not isinstance(node, dict):
            return ''
        if node.get('type') == 'text':
            return node.get('text', '')
        if node.get('type') == 'hardBreak':
            return '\n'
        return ''.join(walk(child) for child in node.get('content', [])) + ('\n' if node.get('type') in ('paragraph', 'heading', 'listItem') else '')
    return walk(data.get('content')).strip() or None


class AllforyoungCollector(BaseCollector):
    name = 'allforyoung'
    hosts = ['www.allforyoung.com', 'api.allforyoung.com']
    list_url = 'https://www.allforyoung.com/posts/contest'
    terms_url = 'https://www.allforyoung.com/legal/terms'

    def parse_list(self, payload, limit=10):
        data = validated_data(payload)
        if not isinstance(data, list):
            raise CollectionError('expected list data')
        records = []
        for entry in data[:limit]:
            item = Contest(self.name, f'https://www.allforyoung.com/posts/{entry["id"]}',
                           title=entry.get('title'), organization=entry.get('organization'),
                           categories=[tag['name'] for tag in entry.get('tags', [])] or None)
            item.evidence['list'] = {'url': API + '?category=contest&page=1&per_page=10', 'id': entry['id'], 'source_category': entry.get('category')}
            records.append(item)
        return records

    def collect_list(self, limit):
        html = self.http.request(self.list_url, 'list_html').text
        post_links = [a for a in soup(html).select('a[href]') if re.fullmatch(r'/posts/\d+', a['href'])]
        self.checks['rendering'] = {'html_post_links': len(post_links),
                                    'note': 'HTML shell is not a complete list; use public JSON used by the site.'}
        url = API + '?' + urlencode({'category': 'contest', 'page': 1, 'per_page': 10})
        self.list_payload = self.http.json(url, 'list_json')
        self.checks['pagination_metadata'] = self.list_payload.get('meta')
        return self.parse_list(self.list_payload, limit)

    def parse_detail(self, item, data):
        item.title = data.get('title') or item.title
        item.organization = data.get('organization') or item.organization
        item.categories = [tag['name'] for tag in data.get('tags', [])] or item.categories
        item.recruitment_start_date = data.get('start_date') or None
        item.recruitment_end_date = data.get('end_at') or None
        item.application_url = data.get('apply_url') or None
        item.description = content_lines(data)
        lines = (item.description or '').splitlines()
        eligibility = []
        for i, line in enumerate(lines):
            if re.search(r'참가자격|지원자격|응모자격|참가대상', line):
                eligibility.append(line)
                if re.sub(r'[^가-힣]', '', line) in ('참가자격', '지원자격', '응모자격', '참가대상') and i + 1 < len(lines):
                    eligibility.append(lines[i + 1])
        item.eligibility = '\n'.join(eligibility) or None
        item.participation_mode = '\n'.join(line for line in lines if re.search(r'팀당 참가인원|개인\s*(?:또는|및|/|·)\s*팀|개인\s*참가|팀\s*참가|팀\s*참여', line)) or None
        prize_lines = [line for line in lines if re.search(r'(?:상금|시상|현금|상품권).*\d|(?:대상|우수상|장려상|참가상).*\d', line)]
        item.prizes_and_benefits = '\n'.join(prize_lines) or None
        # Application links can be Google Forms/Kakao: do not relabel them as official sites.
        parsed = soup(data.get('content_html') or '')
        for paragraph in parsed.select('p'):
            if '공식 홈페이지' in paragraph.get_text():
                link = paragraph.find('a', href=True)
                if link and urlsplit(link['href']).scheme in ('http', 'https'):
                    item.official_website_url = link['href']
        item.evidence['detail'] = {'url': API + str(data['id']) + '/',
            'field_paths': {'organization': 'data.organization (combined; do not split host/organizer)',
                            'recruitment_start_date': 'data.start_date', 'recruitment_end_date': 'data.end_at',
                            'application_url': 'data.apply_url', 'description': 'data.content_html / data.content'},
            'text_fields': 'verbatim matching source lines; null when no explicit match',
            'files': data.get('files') or [], 'poster_url': data.get('poster_url')}

    def collect_detail(self, item):
        post_id = item.source_url.rsplit('/', 1)[-1]
        payload = self.http.json(API + post_id + '/', 'detail_json')
        self.parse_detail(item, validated_data(payload))

    def check_features(self):
        tests = [('keyword', {'category': 'contest', 'q': 'KPR', 'page': 1, 'per_page': 10}),
                 ('tags', {'category': 'contest', 'tags': 19, 'page': 1, 'per_page': 10}),
                 ('page2', {'category': 'contest', 'page': 2, 'per_page': 10})]
        baseline = {entry['id'] for entry in validated_data(self.list_payload)}
        for name, params in tests:
            url = API + '?' + urlencode(params)
            payload = self.http.json(url, f'{name}_probe')
            data = validated_data(payload)
            if not isinstance(data, list):
                raise CollectionError('feature response data must be list')
            if name == 'keyword':
                predicate = bool(data) and all('kpr' in (entry.get('title', '') + entry.get('organization', '')).lower() for entry in data)
            elif name == 'tags':
                predicate = bool(data) and all(any(tag['id'] == 19 for tag in entry.get('tags', [])) for entry in data)
            else:
                predicate = bool(data) and not baseline.intersection(entry['id'] for entry in data)
            self.checks[name] = {'url': url, 'http_and_semantics_verified': predicate,
                                 'returned_count': len(data), 'meta': payload.get('meta')}
        # Confirm actual human-facing detail HTML also contains the announcement.
        item = next((entry for entry in validated_data(self.list_payload) if 'KPR' in entry.get('title', '')), None)
        if item:
            url = f'https://www.allforyoung.com/posts/{item["id"]}'
            html = self.http.request(url, 'detail_html_probe').text
            self.checks['detail_html'] = {'url': url, 'title_in_html': item['title'] in soup(html).get_text()}
