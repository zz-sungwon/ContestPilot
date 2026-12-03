import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from collectors.allforyoung import AllforyoungCollector
from collectors.campuspick import CampuspickCollector
from collectors.linkareer import LinkareerCollector
from schemas.contest import Contest

COLLECTORS = {'linkareer': LinkareerCollector, 'allforyoung': AllforyoungCollector, 'campuspick': CampuspickCollector}


def main():
    parser = argparse.ArgumentParser(description='Anonymous, bounded contest collection PoC')
    parser.add_argument('--site', choices=['all', *COLLECTORS], default='all')
    parser.add_argument('--limit', type=int, choices=range(1, 11), default=10)
    parser.add_argument('--details', type=int, choices=range(0, 4), default=3)
    parser.add_argument('--no-feature-checks', action='store_true')
    parser.add_argument('--output', type=Path, default=Path(__file__).parent)
    parser.add_argument('--reparse', action='store_true', help='Reparse saved real HTTP responses without any network requests')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / 'results').mkdir(exist_ok=True)
    summary = {'collected_at': datetime.now(timezone.utc).isoformat(), 'sites': {}}
    for name, collector in COLLECTORS.items():
        if args.site not in ('all', name):
            continue
        if args.reparse:
            result = json.loads((args.output / 'results' / f'{name}.json').read_text(encoding='utf-8'))
            original = result['metrics'].copy()
            parser_instance = collector(args.output)
            by_url = {event['url']: event for event in result['requests'] if event['purpose'] in ('detail', 'detail_json')}
            for index, record in enumerate(result['records']):
                if record['detail_status'] == 'not_tested':
                    continue
                url = record['source_url'] if name != 'allforyoung' else f'https://api.allforyoung.com/api/v2/posts/{record["source_url"].rsplit("/", 1)[-1]}/'
                event = by_url.get(url)
                if not event or event.get('status') != 200:
                    continue
                body = (args.output / event['artifact']).read_text(encoding='utf-8')
                item = Contest(**record)
                # Reset derived fields so repeated offline parsing is idempotent.
                item.description = item.eligibility = item.participation_mode = item.prizes_and_benefits = None
                if name == 'allforyoung':
                    parser_instance.parse_detail(item, json.loads(body)['data'])
                else:
                    parser_instance.parse_detail(item, body)
                item.detail_status = 'success' if item.description else 'parse_failed'
                result['records'][index] = item.to_dict()
            result['metrics']['detail_succeeded'] = sum(item['detail_status'] == 'success' for item in result['records'])
            result['offline_reparse'] = {'at': datetime.now(timezone.utc).isoformat(), 'network_requests': 0,
                                        'note': 'HTTP timing/counts remain those of the original live run.',
                                        'original_live_metrics': result.get('offline_reparse', {}).get('original_live_metrics', original)}
            if name == 'allforyoung':
                result['checks']['policy_review'] = {'status': 'hold_further_collection',
                    'reason': 'Terms article 12 restricts database subset copying/transmission without source approval; live collector now stops after policy check.',
                    'note': 'These captures predate full policy review; technical availability does not establish permission.'}
        else:
            result = collector(args.output).run(args.limit, args.details, not args.no_feature_checks)
        (args.output / 'results' / f'{name}.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        summary['sites'][name] = result['metrics']
        print(name, json.dumps(result['metrics'], ensure_ascii=False), flush=True)
    (args.output / 'results' / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
