# MyOwnFridge API (백엔드)

냉장고 재료·유통기한을 등록하면 레시피를 추천하고 장보기 리스트를 만들어 주는 웹의 백엔드. 3명이 2주(~12/13 발표) 동안 만든다.
백엔드 담당은 Python·Django가 처음이다. **사용자가 코드를 이해하고 직접 설명할 수 있게 돕는 것**이 목표다.

## 스택 (바꾸지 않는다)

- Python, Django, Django REST Framework, SimpleJWT(로그인 토큰), PostgreSQL
- 앱은 `fridge` 하나, 설정은 `config/settings.py`
- 프론트는 별도 저장소 `myownfridge_web` (Next.js, http://localhost:3000)
- 새 패키지는 사용자에게 먼저 묻고 설치한다. 설치하면 `pip freeze > requirements.txt`로 갱신한다

## 코드 쓸 때

- 요청을 푸는 가장 작은 변경만 한다. 부탁하지 않은 기능·파일·리팩터링은 하지 않는다
- 주소는 `/api/...`로 시작한다
- 모든 API는 로그인이 필요하다(기본 설정). 데이터는 **반드시 `request.user`로 걸러서** 본인 것만 읽고 쓴다. 다른 사람 냉장고가 보이면 안 된다
- 모델을 바꾸면 `makemigrations`로 생긴 파일도 같이 커밋한다
- 바꾼 뒤 무엇을 왜 바꿨는지 쉬운 한국어로 설명한다. 어려운 용어(뷰, 시리얼라이저, 마이그레이션 등)는 한 줄로 풀어 준다
- 끝나면 `python manage.py check`를 돌려 통과를 확인한다

## 깃 규칙

- `main`, `develop`에 직접 push하지 않는다. 이슈 → `feat/번호-내용` 브랜치 → PR → 팀원 1명 승인 → Squash and merge
- 브랜치는 항상 최신 `develop`에서 만든다. 앞 PR이 필요한 작업은 그 PR이 병합된 뒤에 시작한다 (Squash 때문에 쌓아 올린 PR은 충돌이 난다)
- 커밋 메시지: `feat` `fix` `style` `refactor` `docs` `chore` 중 하나로 시작. 예: `feat: 재료 API 추가 (#5)`
- **커밋·push·PR은 사용자가 시킬 때만** 한다
- `git add .` 대신 바꾼 파일만 하나씩 add한다. 커밋 전에 `git status`로 의도하지 않은 파일이 없는지 확인한다
- `.env`와 `.venv/`는 절대 커밋하지 않는다
- PR 본문은 `.github/pull_request_template.md`를 칸마다 채운다. **"이 코드가 하는 일 (내 말로 한 줄)"은 사용자가 직접 쓰도록** 비워 두고 알려 준다

## 환경

- 팀원 PC는 Windows. 명령은 PowerShell 기준으로 안내한다
- 가상환경을 켜지 않고 `.venv\Scripts\python manage.py ...` 형태로 실행한다
- 실행: `.venv\Scripts\python manage.py runserver` → http://localhost:8000/api/health/
