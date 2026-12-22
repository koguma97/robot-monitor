# Robot Radar

로봇(AMR·휴머노이드) · 비전 · 로봇 파운데이션 모델 · Physical AI · LLM/에이전트 소식을
매시간 모아 보여주는 개인 대시보드예요. 서버 없이 GitHub가 매시간 수집하고 무료로 배포해요. 연구실 논문은 하루 한 번만 새로 받아요(data/labs_cache.json).

## 구성
| 파일 | 역할 |
|---|---|
| `config.json` | 수집 출처, 키워드 사전, 연구실 목록, 생태계 지도 (여기만 고치면 됨) |
| `collect.py` | 수집기. 파이썬 표준 라이브러리만 써서 설치할 게 없어요 |
| `index.html` | 화면. 휴대폰·PC 모두 대응, 다크모드 자동 |
| `data/` | 수집 결과(`data.js`)와 날짜별 키워드 기록(`history/`) |
| `.github/workflows/daily.yml` | 매시간 자동 수집 + GitHub Pages 배포 |

## 내 컴퓨터에서 보기
```bash
python3 collect.py          # 약 1~2분
open index.html             # 또는: python3 -m http.server 8000 → http://localhost:8000
```

## 폰·웹 어디서나 보기 (GitHub Pages, 무료)
1. GitHub에 새 저장소(예: `robot-radar`)를 만들고 이 폴더를 올려요.
2. 저장소 **Settings → Pages → Source: GitHub Actions** 선택.
3. **Actions 탭 → hourly-collect → Run workflow** 로 첫 실행.
4. `https://<아이디>.github.io/robot-radar/` 가 생겨요. 폰에서 열고 **홈 화면에 추가**하면 앱처럼 써요.

공개 저장소의 Pages는 누구나 볼 수 있어요(공개 데이터라 문제는 없음). 비공개로 쓰려면 Cloudflare Pages + Cloudflare Access를 쓰면 돼요.

## 바꾸는 법
- **키워드 추가**: `config.json → keywords`에 `{"kw": "이름", "cat": "vision", "terms": ["영문", "한글"]}`
- **연구실 추가**: `labs`에 교수 풀네임으로 `"arxiv": "au:\"Full Name\""` (동명이인이 많으면 `AND cat:cs.RO`)
- **뉴스 검색어**: `sources.gnews`
- **블로그/커뮤니티 RSS**: `sources.rss` (`"filter": true`면 키워드가 있는 글만 남김)

## 지금 안 되는 것
- 레딧: RSS·JSON을 로그인 페이지로 막아서 꺼 둠 (`sources.reddit`)
- 링크드인·블라인드: 공개 API가 없고 자동 수집이 약관 위반이라 제외
- 조회수: 공개되는 곳이 거의 없어서 추천·점수·댓글 수로 대신함
