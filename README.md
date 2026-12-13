# MyOwnFridge API

MyOwnFridge 백엔드. 프론트는 [myownfridge_web](https://github.com/MyOwnFridge/myownfridge_web).

## 스택

Python · Django · Django REST Framework · SimpleJWT(로그인 토큰) · PostgreSQL

## 처음 실행하기 (Windows PowerShell)

```powershell
git clone https://github.com/MyOwnFridge/myownfridge_api.git
cd myownfridge_api
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
Copy-Item .env.example .env   # 열어서 값 채우기
```

PostgreSQL에 DB를 하나 만든다 (pgAdmin 또는 아래 명령, 비밀번호는 설치 때 정한 것):

```powershell
& "C:\Program Files\PostgreSQL\17\bin\createdb.exe" -U postgres myownfridge
```

```powershell
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py createsuperuser   # 관리자 화면용 계정
.venv\Scripts\python manage.py runserver
```

- http://localhost:8000/api/health/ → `{"status": "ok"}` 이면 성공
- http://localhost:8000/admin/ → 관리자 화면 (데이터 직접 보기·넣기). 배포에서는 Render 환경변수 `DJANGO_ADMIN_URL` 주소로 바뀌고 /admin/ 은 404

### 테스트 데이터 넣기

```powershell
.venv\Scripts\python manage.py loaddata sample          # demo 계정과 재료·장보기 예시
.venv\Scripts\python manage.py changepassword demo      # demo로 로그인하려면 비밀번호 정하기
```

`loaddata`는 한 번만 실행한다. 다시 실행하면 재료가 중복되고 demo 비밀번호가 초기화된다.

### 레시피 넣기

`.env`에 레시피 API 인증키를 넣고 실행한다. 다시 실행하면 최신 내용으로 갱신된다 (1분 정도).

```powershell
.venv\Scripts\python manage.py import_recipes
```

- `FOOD_API_KEY`: [식품안전나라](https://www.foodsafetykorea.go.kr/api/openApiInfo.do?svc_no=COOKRCP01) 조리식품 레시피 DB
- 앱은 `fridge/recipe_picks.py`에 고른 **60개**(한식·양식·일식 20개씩, 나라와 난이도 포함)만 쓴다. 고르지 않은 레시피는 실행할 때 지워진다
- 레시피를 바꾸려면 `recipe_picks.py`의 번호를 고치고 다시 실행한다

## API 규칙

- 주소는 `/api/...` 로 시작한다.
- 로그인: `POST /api/token/` 에 `username`, `password` → `access`, `refresh` 토큰. 프론트는 요청 헤더에 `Authorization: Bearer <access>` 를 붙인다.
- 모든 API는 기본으로 로그인이 필요하다. 데이터는 꼭 `request.user` 로 걸러서 본인 것만 읽고 쓴다.
- 모델을 바꾸면 `python manage.py makemigrations` 로 생긴 파일도 같이 커밋한다.

## 협업 규칙

- `main`, `develop`에 직접 push 금지. 이슈 → `feat/번호-내용` 브랜치 → PR → 리뷰 → Squash and merge.
- 패키지를 새로 설치하면 `pip freeze > requirements.txt` 로 갱신해 같이 올린다.
