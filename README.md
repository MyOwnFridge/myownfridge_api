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
- http://localhost:8000/admin/ → 관리자 화면 (데이터 직접 보기·넣기)

### 테스트 데이터 넣기

```powershell
.venv\Scripts\python manage.py loaddata sample          # demo 계정과 재료·장보기 예시
.venv\Scripts\python manage.py changepassword demo      # demo로 로그인하려면 비밀번호 정하기
```

`loaddata`는 한 번만 실행한다. 다시 실행하면 재료가 중복되고 demo 비밀번호가 초기화된다.

### 레시피 넣기

`.env`에 레시피 API 인증키를 넣고 실행한다. 다시 실행하면 최신 내용으로 갱신된다 (1~2분).

```powershell
.venv\Scripts\python manage.py import_recipes
```

- `FOOD_API_KEY`: [식품안전나라](https://www.foodsafetykorea.go.kr/api/openApiInfo.do?svc_no=COOKRCP01) 조리식품 레시피 DB
- `MAFRA_API_KEY`: [농식품 공공데이터포털](https://data.mafra.go.kr/apply/indexApiPrcuseReqst.do) 레시피 기본정보·재료정보·과정정보 3개 신청, 신청할 때 내 PC의 공인 IP를 적는다
- 키가 비어 있으면 그 레시피만 건너뛴다. 두 곳에 이름이 같은 요리는 사진이 있는 식약처 것만 넣는다

## API 규칙

- 주소는 `/api/...` 로 시작한다.
- 로그인: `POST /api/token/` 에 `username`, `password` → `access`, `refresh` 토큰. 프론트는 요청 헤더에 `Authorization: Bearer <access>` 를 붙인다.
- 모든 API는 기본으로 로그인이 필요하다. 데이터는 꼭 `request.user` 로 걸러서 본인 것만 읽고 쓴다.
- 모델을 바꾸면 `python manage.py makemigrations` 로 생긴 파일도 같이 커밋한다.

## 협업 규칙

- `main`, `develop`에 직접 push 금지. 이슈 → `feat/번호-내용` 브랜치 → PR → 리뷰 → Squash and merge.
- 패키지를 새로 설치하면 `pip freeze > requirements.txt` 로 갱신해 같이 올린다.
