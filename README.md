# AILAB — Cafe24 쇼핑몰 운영 자동화

Cafe24 쇼핑몰의 **데이터 분석·리포팅**과 **마케팅·콘텐츠** 작업을 자동화하는 Python 프로젝트.

Claude Code 멀티에이전트로 운영합니다. 자세한 운영 원칙은 [CLAUDE.md](CLAUDE.md) 참고.

---

## 빠른 시작

### 1) Python 환경

Python 3.11 이상. [uv](https://docs.astral.sh/uv/)를 권장합니다.

```powershell
# uv 사용 시
uv venv
uv pip install -e ".[dev,analysis]"

# 또는 표준 venv
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev,analysis]"
```

### 2) Cafe24 앱 등록

1. https://developers.cafe24.com/ 접속, 개발자 계정 생성.
2. **앱 만들기** → 앱 이름, 권한(scope), Redirect URI 설정.
   - 권장 scope (필요 최소): `mall.read_product mall.read_order mall.read_customer`
   - Redirect URI: `http://localhost:8765/oauth/callback` (로컬 테스트용)
3. **Client ID** / **Client Secret** 발급 확인.

### 3) `.env` 파일 작성

```powershell
Copy-Item .env.example .env
```

`.env`를 열어 발급받은 자격증명 입력:

```
CAFE24_MALL_ID=your-mall
CAFE24_CLIENT_ID=...
CAFE24_CLIENT_SECRET=...
CAFE24_REDIRECT_URI=http://localhost:8765/oauth/callback
CAFE24_SCOPES=mall.read_product mall.read_order mall.read_customer
```

`CAFE24_REFRESH_TOKEN`은 아직 비워둡니다 — 다음 단계에서 채웁니다.

### 4) 초기 OAuth 인증 (최초 1회)

> 아직 초기 OAuth 스크립트를 작성하지 않았습니다.
> 첫 실제 작업 시 `cafe24-api-fetcher` 에이전트가 작성합니다.
> 또는 수동으로:
>
> 1. 브라우저에서: `https://{mall_id}.cafe24api.com/api/v2/oauth/authorize?response_type=code&client_id={client_id}&state=app_install&redirect_uri={redirect_uri}&scope={scopes}`
> 2. 인증 후 받은 `code`로 POST 요청: `https://{mall_id}.cafe24api.com/api/v2/oauth/token` (grant_type=authorization_code)
> 3. 응답의 `refresh_token`을 `.env`에 저장.

### 5) 첫 페치 테스트

Claude Code에서:

```
"@cafe24-api-fetcher 지난 30일 주문 데이터를 가져와줘"
```

---

## 디렉토리 구조

```
AILAB/
├── CLAUDE.md              # Claude 운영 원칙 (자동 로드)
├── .claude/agents/        # 프로젝트 에이전트 정의 (12개)
├── src/cafe24/            # 재사용 가능한 모듈 (client, auth 등)
├── scripts/               # 일회성 스크립트 (OAuth 초기 발급 등)
├── data/
│   ├── raw/               # API 원시 JSON (git 제외)
│   ├── clean/             # 정리된 parquet/CSV (git 제외)
│   └── runs/              # 페치 메타데이터 (git 제외)
├── analyses/              # 분석 스크립트 (추적) + 산출물 (제외)
└── tests/
```

---

## 에이전트 사용 가이드

### Cafe24 도메인

| 에이전트 | 언제 |
|---|---|
| `cafe24-api-fetcher` | Cafe24 API에서 데이터 추출 |
| `cafe24-analyst` | 매출/코호트/RFM/LTV 분석 |
| `cafe24-copywriter` | 한국어 상품 카피 작성 |
| `cafe24-marketer` | SEO 메타·광고 카피·UTM |

### 오케스트레이션

| 에이전트 | 언제 |
|---|---|
| `orchestrator` | 여러 전문가가 필요한 복합 작업 분해 |
| `researcher` | 코드 심층 조사 |
| `critic` | 제안/계획/diff 적대적 검토 |
| `synthesizer` | 여러 에이전트 출력 종합 |

### Python 구현

| 에이전트 | 언제 |
|---|---|
| `python-reviewer` | 코드 리뷰 |
| `python-tester` | 테스트 실행 및 실패 진단 |
| `python-debugger` | 특정 에러 근본 원인 분석 |
| `python-refactor` | 동작 보존 리팩토링 |

---

## 보안 원칙

- **API 자격증명은 환경변수만.** 코드/로그/git 커밋 금지.
- **PII 마스킹.** 고객 이름·전화·주소·이메일은 분석 단계에서 익명화 또는 해시.
- **`data/` 전체 git 제외.**
- **GET-only 디폴트.** Cafe24 API 뮤테이션(상품 등록, 주문 변경 등)은 프롬프트에서 명시 허가 시에만.
- **레이트 리밋 준수.** 80% 도달 시 자동 백오프, 429 회피.

자세한 운영 규칙은 [CLAUDE.md](CLAUDE.md) §0 Project context 참고.
