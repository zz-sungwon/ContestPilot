"""Compact contest chat. Run: python -m streamlit run app.py"""
import html
import os
from urllib.parse import urlsplit
import streamlit as st
from agent.harness import Harness, load_settings
from agent.models import MockModel, OpenAIModel
from agent.state import Session
from schemas.runtime import Conditions
from workflows.contests import select_recommendations

st.set_page_config(page_title='ContestPilot', page_icon='🧭', layout='wide')
st.markdown('''<style>
.block-container {max-width:1000px;padding-top:2rem}
h1,h2,h3 {letter-spacing:-.03em}
.contest-list {width:100%;border-collapse:collapse;margin:12px 0 20px;font-size:15px}
.contest-list th {text-align:left;color:#64748b;font-size:13px;font-weight:500;padding:10px 12px;border-bottom:1px solid #cbd5e1}
.contest-list td {padding:16px 12px;border-bottom:1px solid #e2e8f0;vertical-align:top}
.contest-list a {color:#135e68;text-decoration:none;font-weight:600;line-height:1.6}
.contest-list a:hover {text-decoration:underline}
.contest-list .schedule {width:35%;font-size:14px;line-height:1.7}
@media(max-width:600px){.contest-list td{padding:12px 6px}.contest-list .schedule{width:42%;font-size:12px}}
</style>''', unsafe_allow_html=True)


def render_result(result):
    # Apply current policy to old messages too, without requiring a fresh search.
    rows = select_recommendations(result['recommendations'], Conditions.model_validate(result['conditions']), load_settings())
    st.caption(('실시간 조회' if result['mode'] == 'live' else '저장된 공고 · 시연') + f" · {result['as_of_kst']} 기준")
    if result['finish_reason'] == 'model_or_validation_error':
        st.info('모델 연결을 확인하지 못했습니다. API 키와 모델 설정을 확인해 주세요.')
    elif not rows:
        st.write('지금은 조건에 맞는 공모전을 추천하기 어렵습니다. 관심 분야나 참가 조건을 바꿔서 찾아보세요.')
    else:
        st.write(f'조건에 맞는 공모전 {len(rows)}개를 추렸어요.')
        items = []
        for row in rows:
            title = html.escape(row.get('title') or '제목 미확인')
            url = row.get('source_url', '')
            if urlsplit(url).scheme in ('http', 'https'):
                title = f'<a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{title} ↗</a>'
            start, end = row.get('recruitment_start_date'), row.get('recruitment_end_date')
            schedule = f'{start} ~ {end}' if start and end else f'{end} 마감' if end else '일정 미확인'
            days = row.get('remaining_days')
            suffix = f' · D-{days}' if days is not None and days > 0 else ' · 오늘 마감' if days == 0 else ''
            items.append(f'<tr><td>{title}</td><td class="schedule">{html.escape(schedule + suffix)}</td></tr>')
        st.markdown('<table class="contest-list"><thead><tr><th>공모전</th><th>접수 일정</th></tr></thead><tbody>' + ''.join(items) + '</tbody></table>', unsafe_allow_html=True)
    if show_debug:
        with st.expander('실행 기록', expanded=False):
            m = result['metrics']
            st.caption(f"목록 {m['collected']}건 확인 · 상세 {m['detail_calls']}회 조회 · {m['elapsed_seconds']:.1f}초")
            st.write('세부 오류와 원본 결과는 실행 로그에 저장됩니다.')


with st.sidebar:
    st.title('🧭 ContestPilot')
    st.caption('나의 다음 도전을 찾는 탐색 도우미')
    mode_label = st.radio('데이터 모드', ['오프라인 PoC', '실시간 조회'])
    mode = 'offline' if mode_label == '오프라인 PoC' else 'live'
    model_label = st.radio('판단 모델', ['Mock 시연', 'OpenAI'])
    if model_label == 'Mock 시연':
        st.caption('저장된 예시로 동작을 확인하는 시연 모델입니다.')
    elif not os.getenv('OPENAI_API_KEY'):
        st.warning('실행 환경에 OPENAI_API_KEY를 설정해 주세요.')
    if mode == 'offline':
        from pathlib import Path
        from tools.offline import offline_path
        is_sample = offline_path(Path(__file__).resolve().parent, 'linkareer').parent.name == 'sample_data'
        st.caption('교육용 합성 예제입니다. 실제 공고가 아닙니다.' if is_sample else '2026-11-30에 저장된 공고를 사용합니다.')
    if st.button('새 대화 시작', use_container_width=True):
        st.session_state.session = Session()
        st.session_state.messages = []
    st.divider()
    show_debug = st.checkbox('실행 기록 보기', value=False)

context = (mode, model_label)
if st.session_state.get('context') != context:
    st.session_state.session = Session()
    st.session_state.messages = []
    st.session_state.context = context

st.title('나에게 맞는 공모전 찾기')
st.write('전공과 관심 분야, 참가 조건을 알려주세요.')
st.caption('잘 맞는 공모전만 간결하게 추천해 드려요.')
for message in st.session_state.messages:
    with st.chat_message(message['role']):
        if message['role'] == 'user':
            st.write(message['text'])
        else:
            render_result(message['result'])

request = st.chat_input('예: AI를 활용하는 개인 참가 공모전', max_chars=4000)
if request:
    st.session_state.messages.append({'role': 'user', 'text': request})
    with st.chat_message('user'):
        st.write(request)
    with st.chat_message('assistant'):
        with st.spinner('조건에 맞는 공모전을 확인하고 있어요…'):
            model = MockModel() if model_label == 'Mock 시연' else OpenAIModel()
            result = Harness(model).run(request, st.session_state.session, mode)
        render_result(result)
    st.session_state.messages.append({'role': 'assistant', 'result': result})
