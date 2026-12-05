import json
import re
from collections import defaultdict
from urllib.request import urlopen

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from fridge.models import Recipe, RecipeIngredient
from fridge.recipe_parser import guess_cuisine, parse_ingredients

PAGE_SIZE = 1000  # 두 API 모두 한 번에 최대 1000개

FOOD_URL = 'http://openapi.foodsafetykorea.go.kr/api/{key}/{name}/json/{start}/{end}'
MAFRA_URL = 'http://211.237.50.150:7080/openapi/{key}/json/{name}/{start}/{end}'
MAFRA_RECIPES = 'Grid_20150827000000000226_1'  # 기본정보
MAFRA_INGREDIENTS = 'Grid_20150827000000000227_1'  # 재료정보
MAFRA_STEPS = 'Grid_20150827000000000228_1'  # 조리과정
# 농식품부 기본정보의 나라 구분(NATION_NM): 한식·서양·이탈리아·일본·중국·퓨전·동남아시아. 나머지는 기타
MAFRA_CUISINES = {'한식': '한식', '서양': '양식', '이탈리아': '양식', '일본': '일식'}


def fetch_all(url, key, name):
    """두 API 모두 {name: {총개수, 결과코드, row: [...]}} 형태라 함께 처리"""
    rows, total, start = [], 1, 1
    while start <= total:
        try:
            with urlopen(url.format(key=key, name=name, start=start, end=start + PAGE_SIZE - 1),
                         timeout=120) as response:
                body = json.load(response)
            data = body.get(name, body)  # 농식품부는 오류일 때 name 없이 result만 보냄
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
    """식품의약품안전처 조리식품 레시피"""
    rows = fetch_all(FOOD_URL, key, 'COOKRCP01')
    for row in rows:
        # 원본 문장 끝에 '건진다.a'처럼 붙은 찌꺼기 글자를 제거
        steps = [re.sub(r'(?<=\.)[a-z]$', '', row[f'MANUAL{n:02}'].strip()) for n in range(1, 21)]
        save_recipe(
            row['RCP_SEQ'],
            parse_ingredients(row['RCP_PARTS_DTLS']),
            title=row['RCP_NM'],
            category=row['RCP_PAT2'],
            cuisine=guess_cuisine(row['RCP_NM']),
            method=row['RCP_WAY2'],
            image_url=row['ATT_FILE_NO_MAIN'],
            calories=row['INFO_ENG'],
            ingredients_text=row['RCP_PARTS_DTLS'],
            steps=[step for step in steps if step],
            tip=row['RCP_NA_TIP'],
        )
    return len(rows)


@transaction.atomic
def import_mafra(key):
    """농림축산식품부 레시피: 세 개의 표를 RECIPE_ID로 합침"""
    recipes = fetch_all(MAFRA_URL, key, MAFRA_RECIPES)
    ingredients, texts, steps = defaultdict(dict), defaultdict(list), defaultdict(list)
    for row in fetch_all(MAFRA_URL, key, MAFRA_INGREDIENTS):
        amount = row['IRDNT_CPCTY'] or ''
        texts[row['RECIPE_ID']].append(f"{row['IRDNT_NM']} {amount}".strip())
        # '소금,후추'나 '[양념]간장'처럼 적힌 이름도 나눔 (끝의 쉼표는 소제목으로 오해하지 않게 함)
        for name in parse_ingredients(row['IRDNT_NM'].replace('/', ',') + ','):
            ingredients[row['RECIPE_ID']].setdefault(name, amount)
    for row in sorted(fetch_all(MAFRA_URL, key, MAFRA_STEPS), key=lambda row: row['COOKING_NO']):
        steps[row['RECIPE_ID']].append(f"{row['COOKING_NO']}. {row['COOKING_DC']}")
    food_titles = {
        title.replace(' ', '') for title in
        Recipe.objects.exclude(source_id__startswith='mafra-').values_list('title', flat=True)
    }
    saved = 0
    for row in recipes:
        recipe_id = row['RECIPE_ID']
        source_id = f'mafra-{recipe_id}'  # 식약처 번호와 겹치지 않게 구분
        if row['RECIPE_NM_KO'].replace(' ', '') in food_titles:  # 사진이 있는 식약처 것을 남김
            continue
        saved += 1
        save_recipe(
            source_id,
            ingredients[recipe_id],
            title=row['RECIPE_NM_KO'],
            category=row['TY_NM'] or '',
            cuisine=MAFRA_CUISINES.get(row['NATION_NM'], '기타'),
            calories=re.sub('kcal', '', row['CALORIE'] or '', flags=re.I).strip(),
            cooking_time=row['COOKING_TIME'] or '',
            level=row['LEVEL_NM'] or '',
            servings=row['QNT'] or '',
            summary=row['SUMRY'] or '',
            ingredients_text=', '.join(texts[recipe_id]),
            steps=steps[recipe_id],
        )
    return saved


class Command(BaseCommand):
    help = '공공 API 레시피를 DB에 저장합니다. 다시 실행하면 최신 내용으로 갱신됩니다.'

    def handle(self, *args, **options):
        sources = [
            ('식품의약품안전처', 'FOOD_API_KEY', import_food_safety),
            ('농림축산식품부', 'MAFRA_API_KEY', import_mafra),
        ]
        for label, setting, import_source in sources:
            key = getattr(settings, setting)
            if not key:
                self.stdout.write(self.style.WARNING(f'{label}: .env에 {setting}가 없어 건너뜀'))
                continue
            self.stdout.write(self.style.SUCCESS(f'{label}: 레시피 {import_source(key)}개 저장 완료'))
