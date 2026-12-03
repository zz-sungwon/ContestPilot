# ContestPilot — 맞춤형 공모전 탐색 AI Agent

대학생이 전공·관심 분야·참가 조건에 맞는 공모전을 찾도록 돕는 **Workflow / AI Agent 수업 과제**입니다. 기존 데이터 수집기를 유지하면서, 모델이 필요한 도구와 상세 조회 대상, 탐색 종료 시점을 선택하는 Agent를 결합했습니다.

현재 기본 사용 방식은 **Windows 데스크톱 캘린더 + Gemini**입니다. 저장한 프로필에 따라 앱 실행 중 주기적으로 추천을 확인합니다. 자연어 탐색과 후속 대화를 확인할 수 있는 CLI 및 Streamlit 화면도 유지합니다.

## 해결하려는 문제와 개발 목적

공모전을 찾을 때 여러 사이트를 반복해서 방문하고, 공고마다 참가 자격·관심 분야·마감일을 직접 비교해야 합니다. 관심 있는 공고를 찾더라도 일정 확인을 놓치기 쉽습니다.

ContestPilot은 이 과정을 줄이기 위해 전공과 관심 분야, 필요한 준비 기간을 저장하고 조건이 확인된 공고를 PC 달력에서 알려주는 서비스로 설계했습니다. 수업에서 배운 Workflow와 Agent의 역할을 실제 수집·판단·알림 과정에 적용하고, 작은 범위라도 실행과 테스트가 가능한 프로그램을 만드는 것이 목적입니다.

## 실행 화면과 시연 영상

사용자가 제공한 **Windows 데스크톱 앱 시연 영상**입니다. 프로필 설정, 추천 결과 표시, 마감 달력과 날짜별 목록을 확인할 수 있습니다. 길이는 약 **1분 34초**입니다.

[![ContestPilot 실행 화면 — 시연 영상 열기](docs/media/contestpilot-demo.jpg)](docs/media/contestpilot-demo.mp4)

[시연 영상 파일 보기](docs/media/contestpilot-demo.mp4) · [MP4 원본 열기·다운로드](https://raw.githubusercontent.com/zz-sungwon/ContestPilot/main/docs/media/contestpilot-demo.mp4) · [영상 정보](docs/media/README.md)

미리보기 이미지는 영상의 실제 화면에서 추출했습니다. 영상의 공고·일정은 촬영 당시 결과이며, 현재 실시간 조회 결과와 달라질 수 있습니다.

제출 항목별 상태와 5분 발표 안내는 [과제 제출 점검표](docs/SUBMISSION.md)에 정리했습니다.

## 주요 기능

- 전공·관심 키워드·개인 참가·현금 상금·최소 준비 기간을 조건으로 탐색
- 목록 탐색 후 정보가 부족한 후보의 상세를 선택적으로 확인
- KST 날짜 비교, 명확한 자격 조건 검사, 중복 제거와 출처 간 충돌 표시
- 자격이 확인되고 점수 기준을 통과한 공고만 추천하며 빈 결과 허용
- 월간 마감 달력, 시스템 트레이, 주기적 확인, 새 추천 및 마감 7·3·1일 전 알림
- 프로필과 별도로 Gemini 키를 한 번 등록하고 Windows DPAPI로 암호화해 보관
- 반복·도구·시간·토큰 제한, JSONL 실행 로그, 테스트 및 시나리오 평가

링커리어는 최대 5페이지·100건, 캠퍼스픽은 현재 공개 HTML 목록을 읽습니다. 상세는 소스당 최대 12건이며 기존 HTTP 상한 25회와 요청 간격을 유지합니다. **요즘것들 어댑터는 보존되어 있으나 실시간 수집은 정책 보류 상태**입니다. 세 사이트 전체 데이터를 수집하는 서비스는 아닙니다.

## 기술 스택

| 영역 | 기술과 선택 이유 |
|---|---|
| 실행 환경 | Python 3.11 이상. 기존 수집기 재사용. 검증 환경은 Windows / Python 3.14.3 |
| 데이터 수집 | requests, BeautifulSoup, 내장 JSON 파싱으로 공개 HTML·상태 데이터 처리 |
| 데이터 계약 | dataclass 공고 구조, Pydantic 모델·도구 입력 검증 |
| 모델 | Gemini REST, 선택적 OpenAI REST, 별도 규칙 기반 MockModel |
| Agent 실행 | 직접 만든 Harness, ThreadPoolExecutor 소스별 병렬 조회 |
| 화면 | Tkinter·pystray·Pillow 데스크톱, 별도 Streamlit 자연어 화면 |
| 저장·검증 | JSON/JSONL, unittest, Streamlit AppTest. 외부 DB 없이 재현 |
| 배포 | 선택적 PyInstaller 폴더형 Windows EXE |

LangChain/LangGraph, 벡터 DB, RAG, MCP 서버는 사용하지 않습니다.

## 시스템 아키텍처와 실행 흐름

```mermaid
flowchart TD
    P[저장된 전공·관심 분야·준비 기간] --> D[Windows 달력 / 앱 내 주기적 확인]
    U[자연어 요청 / 후속 요청] --> C[CLI 또는 Streamlit]
    D --> PM[ProfileModel: 저장 조건 적용]
    C --> S[Session: 조건·공고·이전 추천]
    PM --> H[Harness: 현재 상태 관찰]
    S --> H
    H --> B{반복·도구·시간·토큰 예산}
    B -->|사용 가능| M[Gemini / OpenAI: 다음 행동 결정]
    B -->|제한 도달| O[종료 사유와 현재 결과]
    M --> V[Pydantic 함수 입력 검증]
    V --> Q[set_conditions: 조건 설정]
    V --> T[Tool Registry]
    T --> L[search_contests: 소스별 목록 조회]
    T --> F[get_contest_detail / get_contest_details]
    T --> W[중복 제거 / 필수 조건 필터]
    L --> A[기존 수집기 + 확장 수집 어댑터]
    F --> A
    A --> E[Workflow: 정규화·중복·날짜·자격 평가]
    Q --> E
    W --> E
    E --> H
    V --> Z[finish: 후보 ID와 인용 근거 선택]
    Z --> G[인용 일치 검증·점수 계산·추천 기준 검사]
    G --> O
    O --> R[달력·제목·일정 / CLI 결과]
    H -.-> LOG[실행별 JSONL / 결과 JSON]
    MOCK[MockModel: 규칙 기반 시연] -.-> V
```

수집·중복·날짜 비교처럼 반복적인 처리는 일반 코드가 수행합니다. 실제 모델 모드에서는 모델이 `set_conditions`, 도구 호출, `finish` 중 다음 행동을 결정합니다. Harness는 입력을 검증하고 실행한 뒤 상태를 다시 평가합니다. 전체 행동 순서를 고정하지 않습니다.

데스크톱에서는 `ProfileModel`이 폼에 저장한 조건을 우선 적용해 모델이 전공이나 준비 기간을 임의로 바꾸지 못하게 합니다. 이후 탐색과 후보 판단을 모델에 위임합니다. CLI/Streamlit의 후속 대화는 같은 `Session` 안에서 이전 조건과 공고를 재사용합니다.

## 수업 개념과 코드의 대응

| 개념 | 실제 적용 범위 | 근거 코드 |
|---|---|---|
| Workflow | 적용. 정규화, 중복·충돌, 날짜·자격, 점수·추천 기준의 결정론적 처리 | `workflows/contests.py` |
| Orchestration | 적용. 관찰 → 모델 결정 → 입력 검증 → 도구 실행 → 평가 → 반복/종료 관리 | `agent/harness.py`, `guardrails/budget.py` |
| Prompt Chaining | 별도 체인 미구현. 조건 추출 결과·도구 결과는 다음 판단으로 이어지지만 이는 상태를 전달하는 Agent Loop이며, 여러 전용 프롬프트를 순차 실행하는 체인은 없음 | `agent/models.py:SYSTEM`, `Harness.run/observe` |
| Routing | 적용. 모델의 함수 선택을 Registry가 처리기에 연결하고 live/offline·사이트·보류 상태로 분기. 별도 LLM 라우터 모델은 없음 | `tools/registry.py` |
| Tool Calling | 적용. Gemini/OpenAI 함수 호출을 Pydantic 계약과 연결. 목록·단일 상세·묶음 상세·중복·필터의 5개 도구와 조건 설정·종료의 2개 제어 함수 | `agent/models.py`, `schemas/runtime.py` |
| Memory | 적용. 세션 조건·공고·이전 추천·최근 대화 메타데이터 재사용. 데스크톱 프로필·추천·알림 이력은 로컬 저장. 벡터 검색이나 모델 영구 학습은 없음 | `agent/state.py`, `desktop_app/core.py` |
| Evaluation | 적용. 단계별 조건·정보 부족 재평가, 최종 인용·추천 기준 검사, 10개 회귀 시나리오. 독립 LLM 심사 모델이나 추천 정확도 gold set 평가는 없음 | `workflows/contests.py`, `evals/run.py`, `tests/` |
| MCP | **미적용.** Python 함수와 공급자 Function Calling 직접 연결. MCP 클라이언트·서버·전송 계층 없음 | `tools/registry.py` |

## 디렉터리 구조

```text
.
├── desktop.py / desktop_app/    # Windows 달력·설정·알림·키 보관
├── app.py                      # Streamlit 자연어 UI
├── run_agent.py                # CLI Agent 실행
├── main.py                     # 기존 수집기 진입점
├── collectors/                 # 기존 사이트 수집기
├── tools/                      # 계약·Registry·확장 수집·오프라인 경로
├── agent/                      # 모델·Harness·세션/실행 상태
├── workflows/                  # 조건 검사·중복·점수
├── schemas/ / guardrails/      # 데이터 계약 / 실행 제한
├── sample_data/                # 공개 합성 예제 30건·상세 9건
├── tests/ / evals/             # 테스트 / 10개 평가 시나리오
├── assets/ / docs/             # 아이콘 / 아키텍처·시연·검증·사용법
├── PRD.md / config.json        # 최초 요구사항 / 현재 실행 제한
├── requirements*.txt           # 실행·환경 스냅샷·빌드 의존성
├── .env.example / .gitignore
└── build_desktop.py             # Windows EXE 빌드
```

로컬 전용 `results/`, `evidence/`, `tests/fixtures/`는 기존 실제 수집 자료이며 GitHub에는 포함하지 않습니다. `runs/`, `evals/artifacts/`, 빌드·배포 파일, 개인 설정, 캐시·가상환경도 제외합니다. 공개 예제는 원본 캡처를 복제하지 않고 직접 작성한 가상 공고입니다. 실제 수집 성공의 증거로 사용하지 않습니다.

## 설치 및 실행

아래는 **Windows PowerShell**, Python 3.11 이상과 Git이 설치된 환경 기준입니다. Tkinter가 포함된 일반 Python 배포판을 사용합니다. 저장소를 내려받은 뒤 `README.md`가 있는 폴더에서 실행하세요. CLI는 다른 OS에서도 사용할 수 있지만 데스크톱·DPAPI·알림은 Windows 기준입니다.

```powershell
git clone https://github.com/zz-sungwon/ContestPilot.git
cd ContestPilot
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
```

`requirements.txt`는 실행 의존성과 허용 범위입니다. `requirements-lock.txt`는 개발 당시 Windows/Python 3.14.3 패키지 스냅샷으로, OS 공통 잠금 파일은 아닙니다. 환경이 다르면 기본 파일을 사용하세요. EXE 빌드 때만 `requirements-build.txt`를 추가 설치합니다.

### API 키 없이 Workflow 시연

```powershell
.\.venv\Scripts\python.exe run_agent.py "상금이 있고 2주 이상 남은 공모전" --mode offline --model mock --today 2026-11-30
.\.venv\Scripts\python.exe run_agent.py "컴퓨터공학과 대학생 공모전" --today 2026-11-30 --follow-up "앞에서 추천한 공모전 중 혼자 참가 가능한 것만 다시 보여줘"
```

공개 체크아웃은 `sample_data/`의 합성 데이터를 사용합니다. `example.test` 링크는 실제 공고가 아닙니다. Mock는 규칙 기반 시연이며 LLM 호출이 아닙니다. 기준일을 고정하지 않으면 현재 날짜를 적용하므로 시간이 지나면 예제가 만료됩니다.

### Windows 데스크톱 — Gemini

```powershell
.\.venv\Scripts\python.exe desktop.py
```

1. `내 프로필 · 알림 설정`에서 전공·관심 분야·최소 준비 기간·확인 간격을 저장합니다.
2. `Gemini 키 등록`에서 본인 키와 사용 가능한 모델 이름을 저장합니다.
3. 시작·프로필 저장·키 등록/변경 시 자동 확인하고 이후 설정 간격마다 확인합니다.
4. 마감일을 달력에서 확인하고 제목을 더블클릭해 원본 공고를 엽니다.

키·프로필·추천·로그는 `%LOCALAPPDATA%\ContestPilot\user_data`에 저장합니다. 키는 DPAPI로 암호화하고 프로필 수정 때 유지합니다. X는 트레이로 숨기며 앱 또는 트레이 메뉴에서 완전 종료합니다. PC 종료·절전 중에는 확인하지 않습니다. 로그인 시 자동 실행은 사용자가 선택한 경우에만 설정합니다.

### 환경변수와 실제 Gemini CLI

`.env.example`은 변수 이름의 템플릿이며 **`.env`를 자동으로 읽지 않습니다.** PowerShell 환경변수 또는 데스크톱의 키 등록 화면을 사용하세요. CLI는 데스크톱의 암호화된 키를 자동으로 읽지 않습니다.

```powershell
$env:GEMINI_API_KEY = "본인의_Gemini_API_키"
$env:GEMINI_MODEL = "gemini-3.5-flash-lite"
.\.venv\Scripts\python.exe run_agent.py "컴퓨터공학과 대학생, AI·해커톤·공공데이터 관심, 준비 기간 30일" --mode live --model gemini
```

모델 이름은 코드의 기본값이며, 계정에서 접근할 수 있는 Function Calling 지원 모델로 바꿀 수 있습니다. 키 권한·사용량·모델 접근 오류를 구분하며 실패를 Mock 성공으로 바꾸지 않습니다. 실제 모델에 사용자 조건과 공고 내용이 전달되고 본인 API 사용량이 발생합니다.

OpenAI는 선택 사항입니다. `$env:OPENAI_API_KEY`, `$env:OPENAI_MODEL`을 설정하고 CLI에 `--model openai`를 지정합니다. 기본 모델은 `gpt-4.1-mini`입니다. **Streamlit은 현재 Mock/OpenAI만 선택할 수 있으며 Gemini는 데스크톱과 CLI에서 지원합니다.**

### Streamlit 자연어 화면

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

표시되는 로컬 주소(기본 `http://127.0.0.1:8501`)를 엽니다. 기본은 오프라인·Mock이며 데이터와 모델 모드를 각각 선택합니다. 후속 요청은 같은 대화의 조건과 결과를 재사용합니다.

### 선택: EXE 빌드

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe build_desktop.py
```

상위 폴더 `dist/windows-gemini-<시각>/ContestPilot/` 및 `dist/ContestPilot-Windows-Gemini.zip`에 생성합니다. EXE만 떼어 옮기지 말고 폴더 전체를 유지하세요. 공개 체크아웃에서 빌드하면 합성 예제를 포함하고 개인 설정·키는 포함하지 않습니다. 코드 서명과 자동 업데이트는 없습니다.

## 실행 예시와 검증

공개 예제 CLI는 목록 30건을 읽고 상세 조회 후 조건을 평가합니다. 결과 JSON의 `finish_reason`, `recommendations`, `metrics`, `sources`와 [제출 검증 기록](docs/VALIDATION.md)을 확인하세요. 위의 첫 시연 명령에서 실제 확인한 출력 일부는 다음과 같습니다.

```json
{
  "finish_reason": "sufficient_results",
  "metrics": {
    "collected": 30,
    "detail_calls": 3,
    "tokens": 0
  }
}
```

예제 추천 제목은 `[교육예제] linkareer 컴퓨터 AI 공공데이터 공모전 2`, 마감은 `2027-02-28`입니다. 이는 합성 예제 실행 결과이며 실제 모집 공고가 아닙니다.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m evals.run
# 위 검사와 원본 보존 검사를 묶어서 실행
.\.venv\Scripts\python.exe run_validation.py
```

공개 저장소에는 비공개 원본 HTML이 없어 기존 파서 테스트 중 캡처 의존 8개는 사유를 표시하고 건너뜁니다. 캡처가 필요 없는 기존 검사와 합성 파서·오프라인 테스트, Agent·Gemini·데스크톱·Streamlit 검사는 실행합니다. 로컬 원본이 있으면 기존 파서 테스트도 실행합니다. `verify_project.py`의 원본 비교는 공개 체크아웃에서 명시적으로 생략합니다.

평가는 실제 LLM 추천 정확도 측정이 아니라 Mock·스크립트 행동·장애 주입을 통한 회귀 검사입니다. 실제 Gemini 연동은 이전 개발 과정에서 확인했지만 재현하려면 본인 키·네트워크·현재 사이트 접근이 필요합니다. 로그는 `runs/<실행 ID>/agent.jsonl`, `result.json`, 평가는 `evals/artifacts/report.json`에 생성합니다.

## 현재 한계와 향후 개선

- 제한된 공개 목록 탐색이며 이미지/PDF 전용 정보는 추출하지 않습니다.
- 복잡한 학적·나이·지역·전공 조건은 확인이 필요해 추천에서 빠질 수 있습니다. 참가 전 원문 확인이 필요합니다.
- 인용 문자열 일치는 근거를 검사할 뿐 내용의 진실성이나 모든 프롬프트 인젝션 방어를 보장하지 않습니다.
- 시간 제한은 호출 경계·HTTP 타임아웃 기준이며 OS/DNS 지연과 진행 중 요청의 강제 종료는 구현하지 않았습니다.
- 적합도는 상대 점수이며 합격 확률이 아닙니다. 독립적인 사람 평가·LLM gold set 평가는 향후 과제입니다.
- 메모리는 세션·로컬 파일 범위입니다. 계정·외부 DB·기기 동기화·RAG·Multi-Agent·MCP는 없습니다.
- 승인된 공식 피드, 자격·모집 단계 정규화, 독립 평가 데이터, 일정 동기화·배포 서명을 개선 방향으로 둡니다.

## 참고 자료와 오픈소스·AI 도구 활용

개발 과정에서 **OpenAI ChatGPT/Codex**를 제공된 PRD 검토, 코드 작성·수정, 오류 분석, 테스트·실행 확인, 문서 작성과 GitHub 제출 정리에 활용했습니다. 앱에서 실행되는 추천 모델은 기본 **Gemini API**이며, 개발 보조 도구와 구분합니다. MockModel은 별도의 규칙 기반 시연입니다. 실행 검증 범위와 실제 LLM 품질 평가의 한계는 [검증 기록](docs/VALIDATION.md)에 명시했습니다.

기존 공모전 수집 PoC의 수집기·공고 스키마·테스트를 재사용했고, 그 위에 도구 계약, Harness, 조건 Workflow와 화면을 추가했습니다. 기존 구현 설명은 [PoC README](docs/POC-README.md), 최초 요구사항은 [PRD](PRD.md)에 보존했습니다.

| 활용 기술·자료 | 사용한 부분 | 공식 출처 |
|---|---|---|
| Gemini API | 모델의 함수 선택과 구조화된 인자 반환 | [Function Calling](https://ai.google.dev/gemini-api/docs/function-calling) |
| OpenAI API | 선택적 OpenAI 모델 어댑터 | [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) |
| Python / Tkinter | Agent 실행과 데스크톱 달력·설정 화면 | [Tkinter 문서](https://docs.python.org/3/library/tkinter.html) |
| Requests | 사이트 수집과 모델 REST API 요청 | [Requests 문서](https://requests.readthedocs.io/en/latest/) |
| Beautiful Soup | HTML과 내장 데이터 파싱 | [Beautiful Soup 문서](https://www.crummy.com/software/BeautifulSoup/bs4/doc/) |
| Pydantic | 도구 입력·모델 출력의 데이터 계약 | [Pydantic 문서](https://docs.pydantic.dev/latest/) |
| Streamlit | 자연어 시연 UI와 화면 테스트 | [Streamlit 문서](https://docs.streamlit.io/) |
| pystray / Pillow | 트레이 아이콘과 이미지 처리 | [pystray 문서](https://pystray.readthedocs.io/en/latest/), [Pillow 문서](https://pillow.readthedocs.io/en/stable/) |
| PyInstaller | 선택적 Windows EXE 빌드 | [PyInstaller 문서](https://pyinstaller.org/en/stable/) |
| ChatGPT / Codex | 개발·검증·문서화 보조 | [ChatGPT](https://openai.com/chatgpt/), [Codex](https://openai.com/codex/) |

공모전 정보의 출처는 [링커리어](https://linkareer.com/list/contest), [캠퍼스픽](https://www.campuspick.com/contest), 기존 PoC의 [요즘것들](https://www.allforyoung.com/posts/contest)입니다. 요즘것들은 현재 실시간 수집을 보류합니다. 원본 수집 자료는 공개 저장소에서 제외하고, 공개 재현에는 직접 작성한 [합성 예제](sample_data/README.md)를 사용합니다. 라이브러리는 의존성으로 사용하며 버전은 `requirements*.txt`에 기록했습니다.

최초 요구사항은 [PRD](PRD.md), 현재 설계는 [아키텍처](docs/ARCHITECTURE.md), 발표 예시는 [시연 안내](docs/DEMO.md), 데스크톱 사용법은 [사용 안내](docs/DESKTOP.txt)에 있습니다. PRD 이후 추가된 데스크톱·주기적 확인·Gemini 지원의 현재 상태는 이 README를 기준으로 합니다.
