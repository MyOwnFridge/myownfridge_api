import json
import re
from urllib.request import urlopen

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from fridge.models import Recipe, RecipeIngredient
from fridge.recipe_parser import parse_ingredients
from fridge.recipe_picks import PICKS

PAGE_SIZE = 1000  # API 는 한 번에 최대 1000개

FOOD_URL = 'http://openapi.foodsafetykorea.go.kr/api/{key}/{name}/json/{start}/{end}'


def fetch_all(url, key, name):
    """{name: {총개수, 결과코드, row: [...]}} 형태의 응답을 쪽마다 받아 합친다"""
    rows, total, start = [], 1, 1
    while start <= total:
        try:
            with urlopen(url.format(key=key, name=name, start=start, end=start + PAGE_SIZE - 1),
                         timeout=120) as response:
                body = json.load(response)
            data = body.get(name, body)  # 오류일 때는 name 없이 결과만 올 수 있다
            result = data.get('RESULT') or data['result']
            code = result.get('CODE') or result['code']
            if code != 'INFO-000':
                raise CommandError(f"{name} API 오류: {result.get('MSG') or result.get('message')}")
            total = int(data.get('total_count') or data['totalCnt'])
            rows += data['row']
        except (OSError, ValueError, KeyError) as error:
            raise CommandError(f'{name} API 호출 실패: {error}')
        start += PAGE_SIZE
    if len(rows) < total:  # 재료가 빠진 레시피가 저장되는 것을 막음
        raise CommandError(f'{name}: 전체 {total}행 중 {len(rows)}행만 받아 저장하지 않았습니다.')
    return rows


def save_recipe(source_id, ingredients, **fields):
    recipe, _ = Recipe.objects.update_or_create(source_id=source_id, defaults=fields)
    recipe.ingredients.all().delete()
    RecipeIngredient.objects.bulk_create(
        RecipeIngredient(recipe=recipe, name=name, amount=amount)
        for name, amount in ingredients.items()
    )


@transaction.atomic  # 중간에 실패하면 전부 되돌림
def import_food_safety(key):
    """식품의약품안전처 조리식품 레시피 중 recipe_picks.PICKS 에 고른 60개만 저장하고, 나머지 레시피는 지운다"""
    rows = [row for row in fetch_all(FOOD_URL, key, 'COOKRCP01') if row['RCP_SEQ'] in PICKS]
    missing = set(PICKS) - {row['RCP_SEQ'] for row in rows}
    if missing:  # 원본에서 빠진 레시피가 있으면 DB 를 바꾸지 않고 멈춘다
        raise CommandError(f'고른 레시피 중 {len(missing)}개를 API 에서 찾지 못했습니다: {sorted(missing)}')
    for row in rows:
        cuisine, level = PICKS[row['RCP_SEQ']]
        # 원본 문장 끝에 '건진다.a'처럼 붙은 찌꺼기 글자를 제거
        steps = [re.sub(r'(?<=\.)[a-z]$', '', row[f'MANUAL{n:02}'].strip()) for n in range(1, 21)]
        save_recipe(
            row['RCP_SEQ'],
            parse_ingredients(row['RCP_PARTS_DTLS']),
            title=row['RCP_NM'],
            category=row['RCP_PAT2'],
            cuisine=cuisine,
            level=level,
            method=row['RCP_WAY2'],
            # 원본은 http 가 섞여 있다. https 배포 화면에서 막히지 않게 https 로 저장한다 (식약처 사진은 https 로도 열린다)
            image_url=re.sub(r'^http://', 'https://', row['ATT_FILE_NO_MAIN']),
            calories=row['INFO_ENG'],
            ingredients_text=row['RCP_PARTS_DTLS'],
            steps=[step for step in steps if step],
            tip=row['RCP_NA_TIP'],
        )
    # 고르지 않은 레시피(예전에 넣은 농식품부 레시피 포함)는 지운다. 그 레시피의 찜·좋아요 기록도 같이 지워진다
    Recipe.objects.exclude(source_id__in=PICKS).delete()
    return len(rows)


class Command(BaseCommand):
    help = '고른 레시피 60개(fridge/recipe_picks.py)를 식약처 API 에서 받아 저장합니다. 다시 실행하면 최신 내용으로 갱신됩니다.'

    def handle(self, *args, **options):
        if not settings.FOOD_API_KEY:
            raise CommandError('.env 에 FOOD_API_KEY 가 없습니다.')
        self.stdout.write(self.style.SUCCESS(f'레시피 {import_food_safety(settings.FOOD_API_KEY)}개 저장 완료'))
