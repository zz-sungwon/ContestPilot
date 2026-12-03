"""Regenerate hand-authored teaching examples. No captured site content is read."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from schemas.contest import Contest


def main():
    for site in ('linkareer', 'allforyoung', 'campuspick'):
        records = []
        for index in range(10):
            item = Contest(site, f'https://example.test/{site}/{index}',
                title=f'[교육예제] {site} 컴퓨터 AI 공공데이터 공모전 {index + 1}',
                organization='교육예제', recruitment_end_date='2027-02-28',
                collected_at='2026-11-30T00:00:00+00:00',
                evidence={'synthetic': True, 'list': '직접 작성한 교육용 데이터'})
            detailed = index < 3 if site != 'allforyoung' else index in (1, 2, 3)
            if detailed:
                item.recruitment_start_date = '2026-11-01'
                item.eligibility = '대학생 및 일반인 누구나'
                item.participation_mode = '개인 또는 팀 참가'
                item.prizes_and_benefits = '대상 상금 100만 원'
                item.description = '교육용 가상 공모전입니다. 컴퓨터 AI 공공데이터 아이디어를 제안합니다.'
                item.detail_status = 'success'
            records.append(item.to_dict())
        if site == 'linkareer':
            records[0].update(title='[교육예제] AI 아이디어 공모전', participation_mode=None)
        if site == 'allforyoung':
            records[3].update(title='AI 아이디어 공모전', participation_mode=None)
        payload = {'dataset': 'synthetic-education-v1', 'notice': '실제 공고 또는 수집 성공 증거가 아닙니다.', 'records': records}
        (Path(__file__).parent / f'{site}.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
