import json
from datetime import timedelta
from io import BytesIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone
from rest_framework.test import APITestCase

from .management.commands import import_recipes
from .models import (
    Ingredient, Recipe, RecipeCooked, RecipeFavorite, RecipeIngredient, RecipeReaction, RecipeView, ShoppingItem,
    Survey,
)
from .recipe_parser import normalize, parse_ingredients
from .recipe_picks import PICKS


class IngredientApiTests(APITestCase):
    def setUp(self):
        self.me = User.objects.create_user("me", password="fridge-pass-77")
        self.other = User.objects.create_user("other")
        self.client.force_authenticate(self.me)

    def test_login_required(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get("/api/ingredients/").status_code, 401)

    def test_jwt_login_then_create_and_list(self):
        self.client.force_authenticate(None)
        login = self.client.post("/api/token/", {"username": "me", "password": "fridge-pass-77"})
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")
        for name, expires_at in [("계란", "2026-12-10"), ("소금", None), ("두부", "2026-12-05")]:
            data = {"name": name, "quantity": 1, "unit": "개", "storage": "냉장"}
            if expires_at:
                data["expires_at"] = expires_at
            self.assertEqual(self.client.post("/api/ingredients/", data).status_code, 201)
        names = [row["name"] for row in self.client.get("/api/ingredients/").data]
        self.assertEqual(names, ["두부", "계란", "소금"])  # 유통기한 가까운 순, 없는 것은 맨 뒤
        self.assertTrue(all(i.user == self.me for i in Ingredient.objects.all()))

    def test_user_in_request_is_ignored(self):
        self.client.post("/api/ingredients/", {"name": "우유", "user": self.other.id})
        self.assertEqual(Ingredient.objects.get().user, self.me)

    def test_update_and_delete(self):
        item = Ingredient.objects.create(user=self.me, name="양파")
        response = self.client.patch(f"/api/ingredients/{item.id}/", {"quantity": "2.5"})
        self.assertEqual(response.json()["quantity"], 2.5)  # 글자가 아니라 숫자
        self.assertEqual(self.client.patch(f"/api/ingredients/{item.id}/", {"storage": "김치냉장고"}).status_code, 400)
        self.assertEqual(self.client.delete(f"/api/ingredients/{item.id}/").status_code, 204)

    def test_other_users_ingredient_is_404(self):
        item = Ingredient.objects.create(user=self.other, name="우유")
        self.assertEqual(self.client.get("/api/ingredients/").data, [])
        self.assertEqual(self.client.patch(f"/api/ingredients/{item.id}/", {"name": "x"}).status_code, 404)
        self.assertEqual(self.client.delete(f"/api/ingredients/{item.id}/").status_code, 404)
        self.assertTrue(Ingredient.objects.filter(id=item.id, name="우유").exists())

    def test_category(self):
        response = self.client.post("/api/ingredients/", {"name": "양파", "category": "채소"})
        self.assertEqual(response.data["category"], "채소")
        self.client.post("/api/ingredients/", {"name": "만두"})
        self.assertEqual(Ingredient.objects.get(name="만두").category, "기타")  # 안 보내면 기타
        Ingredient.objects.create(user=self.other, name="당근", category="채소")
        rows = self.client.get("/api/ingredients/", {"category": "채소"}).data
        self.assertEqual([r["name"] for r in rows], ["양파"])  # 종류별 조회도 내 재료만
        self.assertEqual(len(self.client.get("/api/ingredients/").data), 2)
        item = Ingredient.objects.get(name="만두")
        response = self.client.patch(f"/api/ingredients/{item.id}/", {"category": "육류·해산물"})
        self.assertEqual(response.data["category"], "육류·해산물")
        for bad in ["과일", "채소 "]:
            self.assertEqual(self.client.patch(f"/api/ingredients/{item.id}/", {"category": bad}).status_code, 400)

    def test_sample_fixture_has_categories(self):
        call_command("loaddata", "sample", verbosity=0)
        rows = dict(Ingredient.objects.filter(user__username="demo").values_list("name", "category"))
        self.assertEqual(rows["양파"], "채소")
        self.assertEqual(rows["소금"], "양념·소스")


class ShoppingItemApiTests(APITestCase):
    def setUp(self):
        self.me = User.objects.create_user("me")
        self.other = User.objects.create_user("other")
        self.client.force_authenticate(self.me)

    def test_create_check_and_list(self):
        for name in ["대파", "우유"]:
            self.assertEqual(self.client.post("/api/shopping-items/", {"name": name}).status_code, 201)
        milk = ShoppingItem.objects.get(name="우유")
        response = self.client.patch(f"/api/shopping-items/{milk.id}/", {"checked": True})
        self.assertTrue(response.data["checked"])
        rows = self.client.get("/api/shopping-items/").data
        self.assertEqual([(r["name"], r["checked"]) for r in rows], [("대파", False), ("우유", True)])
        self.assertTrue(all(i.user == self.me for i in ShoppingItem.objects.all()))

    def test_quantity_and_unit(self):
        response = self.client.post("/api/shopping-items/", {"name": "양파", "quantity": 2, "unit": "개"})
        self.assertEqual((response.data["quantity"], response.data["unit"]), (2, "개"))  # 글자가 아니라 숫자
        self.client.post("/api/shopping-items/", {"name": "대파"})
        green_onion = ShoppingItem.objects.get(name="대파")
        self.assertEqual((green_onion.quantity, green_onion.unit), (1, ""))  # 안 보내면 1, 단위는 비움
        onion = ShoppingItem.objects.get(name="양파")
        response = self.client.patch(f"/api/shopping-items/{onion.id}/", {"quantity": "1.5", "unit": "kg"})
        self.assertEqual((response.data["quantity"], response.data["unit"]), (1.5, "kg"))
        for bad in [0, -1, "많이"]:
            self.assertEqual(self.client.patch(f"/api/shopping-items/{onion.id}/", {"quantity": bad}).status_code, 400, bad)
        self.assertEqual(self.client.post("/api/shopping-items/", {"name": "우유", "quantity": 0}).status_code, 400)
        onion.refresh_from_db()
        self.assertEqual(float(onion.quantity), 1.5)

    def test_name_saved_like_recipe_ingredients(self):
        # 부족한 재료 목록(suggestions)과 같은 이름이어야 화면이 중복으로 넣지 않는다
        recipe = Recipe.objects.create(source_id="1", title="재료 많은 요리")
        for name in ["달걀", "마늘", "소고기"]:
            recipe.ingredients.create(name=name)
        self.assertEqual(self.client.post("/api/shopping-items/", {"name": "계란"}).data["name"], "달걀")
        self.assertEqual(self.client.post("/api/shopping-items/", {"name": "다진 마늘"}).data["name"], "마늘")
        item = ShoppingItem.objects.get(name="달걀")
        self.assertEqual(self.client.patch(f"/api/shopping-items/{item.id}/", {"name": "쇠고기"}).data["name"], "소고기")
        # 레시피 재료에 없는 이름은 띄어쓰기를 살려 그대로 저장한다
        self.assertEqual(self.client.post("/api/shopping-items/", {"name": " 양파  큰것 "}).data["name"], "양파 큰것")
        # 기호만 보내면 빈 이름이 되므로 거절한다
        for bad in [".", "-", "·"]:
            response = self.client.post("/api/shopping-items/", {"name": bad})
            self.assertEqual(response.status_code, 400, bad)
            self.assertEqual(response.data["name"], ["재료 이름을 입력해 주세요."])

    def test_migration_normalizes_saved_names(self):
        # 이름 정리 전에 저장된 항목도 마이그레이션이 같은 표기로 바꾼다
        from importlib import import_module

        from django.apps import apps

        migration = import_module("fridge.migrations.0012_normalize_shoppingitem_names")
        Recipe.objects.create(source_id="1", title="달걀찜").ingredients.create(name="달걀")
        names = ["계란", "양파", "양파 큰것", "."]
        items = [ShoppingItem.objects.create(user=self.me, name=name) for name in names]
        migration.normalize_names(apps, None)
        for item in items:
            item.refresh_from_db()
        # 레시피 재료에 있는 이름으로만 바뀌고, 빈 이름이 되는 "." 는 그대로 남는다
        self.assertEqual([i.name for i in items], ["달걀", "양파", "양파 큰것", "."])

    def test_put_in_and_take_out(self):
        item = ShoppingItem.objects.create(user=self.me, name="양파", quantity=2, unit="개")
        self.assertTrue(self.client.patch(f"/api/shopping-items/{item.id}/", {"checked": True}).data["checked"])  # 담기
        self.assertFalse(self.client.patch(f"/api/shopping-items/{item.id}/", {"checked": False}).data["checked"])  # X 로 빼기
        item.refresh_from_db()
        self.assertEqual((item.quantity, item.unit), (2, "개"))  # 담고 빼도 수량은 그대로

    def test_delete_is_not_offered(self):
        item = ShoppingItem.objects.create(user=self.me, name="대파")
        self.assertEqual(self.client.delete(f"/api/shopping-items/{item.id}/").status_code, 405)

    def test_other_users_item_is_404(self):
        item = ShoppingItem.objects.create(user=self.other, name="우유")
        self.assertEqual(self.client.get("/api/shopping-items/").data, [])
        self.assertEqual(self.client.patch(f"/api/shopping-items/{item.id}/", {"checked": True}).status_code, 404)
        item.refresh_from_db()
        self.assertFalse(item.checked)


class RecipeParserTests(APITestCase):
    def test_parse(self):
        text = "계란찜\n계란 30g(1/2개), 다진 마늘(5g)\n●양념장 : 저염간장 3g, 참깨 약간<br>닭고기(가슴살, 200g)"
        self.assertEqual(parse_ingredients(text), {
            "달걀": "30g(1/2개)", "마늘": "(5g)", "간장": "3g", "참깨": "약간", "닭고기": "(가슴살, 200g)",
        })

    def test_normalize(self):
        self.assertEqual(normalize(" 다진  대파 "), "대파")
        self.assertEqual(normalize("다진"), "다진")


class ImportRecipesTests(APITestCase):
    def test_fetch_all_pages_and_rejects_partial_data(self):
        def fake_api(available):
            def urlopen(url, timeout):
                start, end = map(int, url.split("/")[-2:])
                self.assertLessEqual(end - start, 1000)  # 한 번에 최대 1000건
                rows = list(range(start, min(end, available) + 1))
                return BytesIO(json.dumps({"G": {
                    "totalCnt": 6104, "result": {"code": "INFO-000"}, "row": rows}}).encode())
            return patch.object(import_recipes, "urlopen", urlopen)

        with fake_api(6104):
            rows = import_recipes.fetch_all(import_recipes.FOOD_URL, "key", "G")
        self.assertEqual(rows, list(range(1, 6105)))
        with fake_api(5000), self.assertRaises(CommandError):
            import_recipes.fetch_all(import_recipes.FOOD_URL, "key", "G")

    def food_rows(self, *ids):
        row = {"RCP_PAT2": "일품", "RCP_WAY2": "끓이기", "ATT_FILE_NO_MAIN": "http://img", "INFO_ENG": "",
               "RCP_PARTS_DTLS": "두부 30g, 다진 대파 5g", "RCP_NA_TIP": "",
               **{f"MANUAL{n:02}": "" for n in range(1, 21)}, "MANUAL01": "1. 끓인다.a"}
        return [{**row, "RCP_SEQ": sid, "RCP_NM": f"요리{sid}"} for sid in ids]

    def test_keeps_only_picks_with_cuisine_and_level(self):
        Recipe.objects.create(source_id="mafra-1", title="농식품부 레시피")  # 예전에 넣은 레시피는 지워진다
        picks = {"1": ("한식", "쉬움"), "2": ("일식", "어려움")}
        with patch.object(import_recipes, "PICKS", picks), \
                patch.object(import_recipes, "fetch_all", lambda url, key, name: self.food_rows("1", "2", "3")):
            self.assertEqual(import_recipes.import_food_safety("key"), 2)
            import_recipes.import_food_safety("key")  # 두 번 실행해도 중복되지 않는다
        self.assertEqual(list(Recipe.objects.order_by("source_id").values_list("source_id", "cuisine", "level")),
                         [("1", "한식", "쉬움"), ("2", "일식", "어려움")])  # 고르지 않은 3번도 저장하지 않는다
        recipe = Recipe.objects.get(source_id="1")
        self.assertEqual(dict(recipe.ingredients.values_list("name", "amount")), {"두부": "30g", "대파": "5g"})
        self.assertEqual(recipe.steps, ["1. 끓인다."])
        self.assertEqual(recipe.image_url, "https://img")  # 원본 http 사진 주소는 https 로 저장

    def test_missing_pick_changes_nothing(self):
        Recipe.objects.create(source_id="mafra-1", title="농식품부 레시피")
        with patch.object(import_recipes, "PICKS", {"1": ("한식", "쉬움"), "9": ("양식", "보통")}), \
                patch.object(import_recipes, "fetch_all", lambda url, key, name: self.food_rows("1")), \
                self.assertRaises(CommandError):
            import_recipes.import_food_safety("key")
        self.assertEqual(list(Recipe.objects.values_list("source_id", flat=True)), ["mafra-1"])  # 그대로

    def test_picks_are_balanced(self):
        from collections import Counter
        self.assertEqual(len(PICKS), 60)
        self.assertEqual(Counter(cuisine for cuisine, _ in PICKS.values()), {"한식": 20, "양식": 20, "일식": 20})
        for cuisine in ["한식", "양식", "일식"]:
            levels = Counter(level for c, level in PICKS.values() if c == cuisine)
            self.assertEqual(levels, {"쉬움": 7, "보통": 7, "어려움": 6}, cuisine)

class RecipeApiTests(APITestCase):
    def setUp(self):
        self.client.force_authenticate(User.objects.create_user("me"))
        self.recipe = Recipe.objects.create(source_id="1", title="두부구이", steps=["1. 굽는다."])
        self.recipe.ingredients.create(name="두부", amount="1모")

    def test_list_and_detail(self):
        rows = self.client.get("/api/recipes/").data["results"]
        self.assertEqual(rows[0]["ingredients"], [{"name": "두부", "amount": "1모"}])
        detail = self.client.get(f"/api/recipes/{self.recipe.id}/").data
        self.assertEqual((detail["title"], detail["steps"]), ("두부구이", ["1. 굽는다."]))

    def test_cuisine_filter(self):
        Recipe.objects.filter(id=self.recipe.id).update(cuisine="한식")
        Recipe.objects.create(source_id="2", title="크림파스타", cuisine="양식")
        self.assertEqual(self.client.get(f"/api/recipes/{self.recipe.id}/").data["cuisine"], "한식")
        self.assertEqual(len(self.client.get("/api/recipes/").data["results"]), 2)
        rows = self.client.get("/api/recipes/", {"cuisine": "양식"}).data["results"]
        self.assertEqual([(r["title"], r["cuisine"]) for r in rows], [("크림파스타", "양식")])
        self.assertEqual(self.client.get("/api/recipes/", {"cuisine": "중식"}).data["results"], [])

    def test_read_only(self):
        self.assertEqual(self.client.post("/api/recipes/", {"title": "x"}).status_code, 405)
        self.assertEqual(self.client.delete(f"/api/recipes/{self.recipe.id}/").status_code, 405)

    def test_anyone_can_read_but_only_logged_in_can_record(self):
        self.client.force_authenticate(None)  # 로그인하지 않았다
        rows = self.client.get("/api/recipes/").data["results"]
        self.assertEqual((rows[0]["title"], rows[0]["my_reaction"], rows[0]["is_favorite"]), ("두부구이", None, False))
        detail = self.client.get(f"/api/recipes/{self.recipe.id}/")
        self.assertEqual((detail.status_code, detail.data["is_favorite"]), (200, False))
        base = f"/api/recipes/{self.recipe.id}"
        self.assertEqual(self.client.post(f"{base}/favorite/").status_code, 401)  # 찜·반응·조회 기록·만들었어요는 로그인해야 한다
        self.assertEqual(self.client.put(f"{base}/reaction/", {"value": 1}).status_code, 401)
        self.assertEqual(self.client.post(f"{base}/view/").status_code, 401)
        self.assertEqual(self.client.post(f"{base}/cooked/").status_code, 401)


class SignupApiTests(APITestCase):
    def setUp(self):
        cache.clear()  # 로그인·가입 횟수 제한(1분 10번)을 테스트마다 새로 센다

    def test_signup_then_login(self):
        account = {"username": "kim", "password": "fridge-pass-77"}
        response = self.client.post("/api/signup/", account)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(set(response.data), {"id", "username"})  # 비밀번호는 응답에 없다
        user = User.objects.get(username="kim")
        self.assertNotEqual(user.password, "fridge-pass-77")  # 해시로 저장
        self.assertFalse(user.is_staff)  # 가입한 사람은 관리자 화면에 못 들어간다
        tokens = self.client.post("/api/token/", account).data
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        self.assertEqual(self.client.get("/api/ingredients/").status_code, 200)

    def test_rejects_bad_input(self):
        User.objects.create_user("kim")
        for data in [
            {"username": "kim", "password": "fridge-pass-77"},  # 이미 있는 아이디
            {"username": "lee", "password": "1234"},  # 짧고 숫자뿐
            {"username": "lee", "password": "password"},  # 너무 흔함
            {"username": "lee"},  # 비밀번호 없음
            {"username": "", "password": "fridge-pass-77"},
            {"username": "ｋｉｍ", "password": "fridge-pass-77"},  # 전각 글자도 저장하면 kim 이라 중복
            {"username": "fridgekim77", "password": "fridgekim77"},  # 아이디와 같은 비밀번호
        ]:
            self.assertEqual(self.client.post("/api/signup/", data).status_code, 400, data)
        self.assertEqual(User.objects.count(), 1)

    def test_nickname(self):
        account = {"username": "kim", "password": "fridge-pass-77"}
        self.assertEqual(self.client.post("/api/signup/", {**account, "nickname": "냉장고요정"}).status_code, 201)
        self.assertEqual(User.objects.get(username="kim").profile.nickname, "냉장고요정")
        self.client.post("/api/signup/", {**account, "username": "lee"})
        self.assertEqual(User.objects.get(username="lee").profile.nickname, "lee")  # 안 보내면 아이디
        response = self.client.post("/api/signup/", {**account, "username": "park", "nickname": "가" * 21})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.filter(username="park").exists())  # 닉네임이 틀리면 계정도 안 생긴다
        long_name = "a" * 30  # 아이디는 150자까지라, 닉네임(20자)에 맞게 잘라 넣는다
        self.assertEqual(self.client.post("/api/signup/", {**account, "username": long_name}).status_code, 201)
        self.assertEqual(User.objects.get(username=long_name).profile.nickname, "a" * 20)

    def test_profile_failure_rolls_back_account(self):
        with patch("fridge.serializers.Profile.objects.create", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.client.post("/api/signup/", {"username": "kim", "password": "fridge-pass-77"})
        self.assertFalse(User.objects.filter(username="kim").exists())  # 계정만 남지 않는다

    def test_username_check(self):
        User.objects.create_user("kim")
        self.client.credentials(HTTP_AUTHORIZATION="Bearer 만료된-토큰")  # 로그인 없이, 오래된 토큰이 있어도 된다
        check = lambda name: self.client.get("/api/signup/check/", {"username": name})
        self.assertEqual(check("lee").data, {"available": True})
        for name in ["kim", "ｋｉｍ", "", "공백 있음", "a" * 151]:  # 이미 있음, 전각 kim, 빈 값, 쓸 수 없는 글자, 너무 김
            response = check(name)
            self.assertEqual(response.status_code, 400, name)
            self.assertIn("username", response.data)
        self.assertEqual(self.client.post("/api/signup/check/").status_code, 405)

    def test_username_check_throttle(self):
        cache.clear()  # 앞 테스트에서 센 횟수를 지운다
        codes = [self.client.get("/api/signup/check/", {"username": "lee"}).status_code for _ in range(31)]
        self.assertEqual((codes[29], codes[30]), (200, 429))  # 1분에 30번까지
        cache.clear()

    def test_login_throttle(self):
        User.objects.create_user("kim", password="fridge-pass-77")
        login = lambda name, ip, **headers: self.client.post(
            "/api/token/", {"username": name, "password": "wrong"}, HTTP_CF_CONNECTING_IP=ip, **headers).status_code
        # X-Forwarded-For 를 매번 바꿔도 같은 손님으로 센다 (위조로 피할 수 없다)
        codes = [login("kim", "1.1.1.1", HTTP_X_FORWARDED_FOR=f"9.9.9.{i}") for i in range(11)]
        self.assertEqual((codes[9], codes[10]), (401, 429))  # 같은 IP·같은 아이디는 1분에 10번까지
        self.assertEqual(login("lee", "1.1.1.1"), 401)  # 같은 IP 라도 다른 아이디는 안 막힌다 (학교 와이파이)
        self.assertEqual(login("kim", "2.2.2.2"), 401)  # 다른 IP 도 안 막힌다
        self.assertEqual(self.client.post("/api/signup/", {"username": "lee", "password": "fridge-pass-77"},
                                          HTTP_CF_CONNECTING_IP="1.1.1.1").status_code, 201)  # 가입은 따로 센다
        cache.clear()

    def test_signup_throttle(self):
        with patch("fridge.views.SignupThrottle.get_rate", return_value="2/minute"):  # 20번 가입은 느려서 한도만 줄여 본다
            codes = [self.client.post("/api/signup/", {"username": f"user{i}", "password": "fridge-pass-77"}).status_code
                     for i in range(3)]
        self.assertEqual(codes, [201, 201, 429])
        cache.clear()

    def test_works_with_stale_token_header(self):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer 만료된-토큰")
        response = self.client.post("/api/signup/", {"username": "kim", "password": "fridge-pass-77"})
        self.assertEqual(response.status_code, 201)


class RecipeFavoriteApiTests(APITestCase):
    def setUp(self):
        self.me = User.objects.create_user("me")
        self.other = User.objects.create_user("other")
        self.client.force_authenticate(self.me)
        self.tofu = Recipe.objects.create(source_id="1", title="두부구이")
        self.tofu.ingredients.create(name="두부", amount="1모")
        self.egg = Recipe.objects.create(source_id="2", title="달걀찜")

    def favorite(self, recipe, method="post"):
        return getattr(self.client, method)(f"/api/recipes/{recipe.id}/favorite/").status_code

    def test_favorite_list_and_unfavorite(self):
        for recipe in [self.tofu, self.egg, self.tofu]:  # 같은 레시피를 두 번 눌러도 하나만
            self.assertEqual(self.favorite(recipe), 201)
        rows = self.client.get("/api/favorites/").data["results"]
        self.assertEqual([r["title"] for r in rows], ["달걀찜", "두부구이"])  # 최근 찜한 것 먼저
        self.assertEqual(rows[1]["ingredients"], [{"name": "두부", "amount": "1모"}])  # 레시피 목록과 같은 모양
        self.assertEqual(set(rows[0]), set(self.client.get("/api/recipes/").data["results"][0]))
        self.assertEqual(self.favorite(self.tofu, "delete"), 204)
        self.assertEqual([r["id"] for r in self.client.get("/api/favorites/").data["results"]], [self.egg.id])

    def test_missing_recipe(self):
        self.assertEqual(self.client.post("/api/recipes/99999/favorite/").status_code, 404)
        self.assertEqual(self.client.delete("/api/recipes/99999/favorite/").status_code, 404)

    def test_only_my_favorites(self):
        RecipeFavorite.objects.create(user=self.other, recipe=self.tofu)
        self.assertEqual(self.client.get("/api/favorites/").data["results"], [])  # 남의 찜은 안 보인다
        self.favorite(self.tofu, "delete")
        self.assertTrue(RecipeFavorite.objects.filter(user=self.other).exists())  # 남의 찜은 그대로
        self.favorite(self.tofu)  # 다른 사람과 같은 레시피를 찜해도 된다, 목록에 한 번만
        self.assertEqual([r["id"] for r in self.client.get("/api/favorites/").data["results"]], [self.tofu.id])

    def test_login_required(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get("/api/favorites/").status_code, 401)
        self.assertEqual(self.favorite(self.tofu), 401)


class RecipeViewApiTests(APITestCase):
    def setUp(self):
        self.me = User.objects.create_user("me")
        self.other = User.objects.create_user("other")
        self.client.force_authenticate(self.me)
        self.recipes = [Recipe.objects.create(source_id=str(n), title=f"요리{n}") for n in range(25)]

    def view(self, recipe):
        return self.client.post(f"/api/recipes/{recipe.id}/view/")

    def test_view_count_and_recent(self):
        first, second = self.recipes[:2]
        self.assertEqual(self.view(first).data, {"view_count": 1})
        self.view(second)
        self.assertEqual(self.view(first).data, {"view_count": 2})  # 다시 보면 조회수는 오르고
        self.assertEqual(RecipeView.objects.count(), 2)  # 기록은 새로 쌓지 않고 시간만 갱신
        rows = self.client.get("/api/recent-recipes/").data["results"]
        self.assertEqual([r["title"] for r in rows], ["요리0", "요리1"])  # 최근 본 것 먼저
        self.assertEqual(rows[0]["view_count"], 2)  # 레시피 목록·상세에도 조회수가 나온다
        self.assertEqual(self.client.get(f"/api/recipes/{first.id}/").data["view_count"], 2)

    def test_cooked_recipes_once_each_latest_first_mine_only(self):
        a, b = self.recipes[:2]
        for r in (a, b, a):  # a를 두 번 만들어도 목록에는 한 번, 마지막에 만든 a가 먼저
            self.client.post(f"/api/recipes/{r.id}/cooked/")
        self.client.force_authenticate(self.other)
        self.client.post(f"/api/recipes/{self.recipes[2].id}/cooked/")
        self.client.force_authenticate(self.me)
        rows = self.client.get("/api/cooked-recipes/").data["results"]
        self.assertEqual([r["title"] for r in rows], ["요리0", "요리1"])

    def test_recent_is_mine_and_at_most_20(self):
        for recipe in self.recipes:
            self.view(recipe)
        self.client.force_authenticate(self.other)
        self.view(self.recipes[0])
        self.assertEqual([r["title"] for r in self.client.get("/api/recent-recipes/").data["results"]], ["요리0"])
        self.client.force_authenticate(self.me)
        page = self.client.get("/api/recent-recipes/").data
        rows = page["results"]
        self.assertEqual(page["count"], 20)  # 한 쪽에는 12개, 전체는 20개까지
        self.assertEqual(rows[0]["title"], "요리24")
        self.assertEqual(rows[0]["view_count"], 1)
        self.assertEqual(Recipe.objects.get(id=self.recipes[0].id).view_count, 2)  # 조회수는 모두의 합

    def test_errors(self):
        self.assertEqual(self.client.post("/api/recipes/99999/view/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/recipes/{self.recipes[0].id}/view/").status_code, 405)  # GET 은 안 됨
        self.client.force_authenticate(None)
        self.assertEqual(self.view(self.recipes[0]).status_code, 401)
        self.assertEqual(self.client.get("/api/recent-recipes/").status_code, 401)


class RecipeReactionApiTests(APITestCase):
    def setUp(self):
        self.me = User.objects.create_user("me")
        self.users = [User.objects.create_user(f"user{n}") for n in range(3)]
        self.client.force_authenticate(self.me)
        self.a, self.b, self.c = [Recipe.objects.create(source_id=str(n), title=t) for n, t in enumerate("가나다")]

    def react(self, recipe, value):
        return self.client.put(f"/api/recipes/{recipe.id}/reaction/", {"value": value}, format="json")

    def row(self, recipe):
        return self.client.get(f"/api/recipes/{recipe.id}/").data

    def test_like_dislike_change_and_cancel(self):
        for user in self.users[:2]:
            RecipeReaction.objects.create(user=user, recipe=self.a, value=1)
        self.assertEqual(self.react(self.a, 1).data, {"value": 1, "like_score": 3})
        self.assertEqual((self.row(self.a)["like_score"], self.row(self.a)["my_reaction"]), (3, 1))
        self.assertEqual(self.react(self.a, -1).data, {"value": -1, "like_score": 1})  # 좋아요 -> 싫어요: +1 이 -1 로
        self.assertEqual(RecipeReaction.objects.filter(user=self.me).count(), 1)  # 반응은 하나만
        self.assertEqual(self.client.delete(f"/api/recipes/{self.a.id}/reaction/").status_code, 204)
        self.assertEqual((self.row(self.a)["like_score"], self.row(self.a)["my_reaction"]), (2, None))
        self.assertEqual(self.client.delete(f"/api/recipes/{self.a.id}/reaction/").status_code, 204)  # 없어도 괜찮다
        self.assertEqual((self.row(self.b)["like_score"], self.row(self.b)["my_reaction"]), (0, None))

    def test_popular_ordering(self):
        RecipeReaction.objects.create(user=self.users[0], recipe=self.b, value=1)
        RecipeReaction.objects.create(user=self.users[1], recipe=self.b, value=1)
        RecipeReaction.objects.create(user=self.users[2], recipe=self.b, value=-1)  # 싫어요가 좋아요 1개를 상쇄: 1점
        RecipeReaction.objects.create(user=self.users[0], recipe=self.a, value=-1)  # -1점
        with self.assertNumQueries(3):  # 레시피 수와 상관없이 개수 1번 + 레시피 1번 + 재료 1번
            rows = self.client.get("/api/recipes/", {"ordering": "-like_score"}).data["results"]
        self.assertEqual([(r["title"], r["like_score"]) for r in rows], [("나", 1), ("다", 0), ("가", -1)])
        self.c.cuisine = "양식"
        self.c.save()
        Recipe.objects.filter(id=self.a.id).update(cuisine="양식")
        rows = self.client.get("/api/recipes/", {"ordering": "-like_score", "cuisine": "양식"}).data["results"]
        self.assertEqual([r["title"] for r in rows], ["다", "가"])
        self.assertEqual([r["title"] for r in self.client.get("/api/recipes/").data["results"]], ["가", "나", "다"])  # 기본은 id 순

    def test_my_reaction_is_only_mine(self):
        RecipeReaction.objects.create(user=self.users[0], recipe=self.a, value=-1)
        self.assertIsNone(self.row(self.a)["my_reaction"])
        self.client.delete(f"/api/recipes/{self.a.id}/reaction/")  # 남의 반응은 그대로
        self.assertEqual(self.row(self.a)["like_score"], -1)
        self.react(self.a, 1)
        self.client.post(f"/api/recipes/{self.a.id}/favorite/")
        self.client.post(f"/api/recipes/{self.a.id}/view/")
        for path in ["/api/favorites/", "/api/recent-recipes/", "/api/recipes/"]:  # 다른 목록에도 같이 나온다
            row = self.client.get(path).data["results"][0]
            self.assertEqual((row["like_score"], row["my_reaction"]), (0, 1), path)

    def test_bad_value_and_login(self):
        for value in [0, 2, "좋아요", None, True]:
            self.assertEqual(self.react(self.a, value).status_code, 400, value)
        self.assertEqual(self.client.put(f"/api/recipes/{self.a.id}/reaction/", {}, format="json").status_code, 400)
        self.assertEqual(self.react(Recipe(id=99999), 1).status_code, 404)
        self.assertEqual(self.client.post(f"/api/recipes/{self.a.id}/reaction/").status_code, 405)
        self.assertFalse(RecipeReaction.objects.exists())
        self.client.force_authenticate(None)
        self.assertEqual(self.react(self.a, 1).status_code, 401)


class MeApiTests(APITestCase):
    def setUp(self):
        self.me = User.objects.create_user("me", password="fridge-pass-77")
        self.other = User.objects.create_user("other")
        self.client.force_authenticate(self.me)
        cache.clear()  # 비밀번호 확인 횟수 제한(1분 5번)을 테스트마다 새로 센다

    def test_password_check_throttle(self):
        wrong = {"old_password": "틀림", "new_password": "new-fridge-88"}
        codes = [self.client.post("/api/me/password/", wrong).status_code for _ in range(4)]
        codes.append(self.client.delete("/api/me/", {"password": "틀림"}).status_code)  # 탈퇴와 합쳐서 센다
        codes.append(self.client.post("/api/me/password/", wrong).status_code)
        self.assertEqual(codes, [400] * 5 + [429])
        self.assertEqual(self.client.delete("/api/me/", {"password": "fridge-pass-77"}).status_code, 429)
        self.assertEqual(self.client.get("/api/me/").status_code, 200)  # 내 정보 보기는 제한 없음
        self.client.force_authenticate(self.other)  # 다른 사용자는 따로 센다
        self.assertEqual(self.client.post("/api/me/password/", wrong).status_code, 400)
        self.assertTrue(User.objects.filter(id=self.me.id).exists())
        cache.clear()

    def test_change_password(self):
        url = "/api/me/password/"
        self.assertEqual(self.client.post(url, {"old_password": "fridge-pass-77", "new_password": "new-fridge-88"}).status_code, 204)
        self.client.force_authenticate(None)  # 새 비밀번호로 로그인되고, 옛 비밀번호는 안 된다
        self.assertEqual(self.client.post("/api/token/", {"username": "me", "password": "new-fridge-88"}).status_code, 200)
        self.assertEqual(self.client.post("/api/token/", {"username": "me", "password": "fridge-pass-77"}).status_code, 401)
        self.assertEqual(self.client.post(url, {"old_password": "new-fridge-88", "new_password": "x"}).status_code, 401)

    def test_change_password_rejects(self):
        url = "/api/me/password/"
        for data, field in [
            ({"old_password": "틀림", "new_password": "new-fridge-88"}, "old_password"),
            ({"old_password": "fridge-pass-77", "new_password": "1234"}, "new_password"),  # 짧고 숫자뿐
            ({"old_password": "fridge-pass-77", "new_password": "password"}, "new_password"),  # 너무 흔함
            ({"old_password": "fridge-pass-77"}, "new_password"),  # 빠짐
        ]:
            response = self.client.post(url, data)
            self.assertEqual(response.status_code, 400, data)
            self.assertIn(field, response.data, data)
        self.assertTrue(User.objects.get(id=self.me.id).check_password("fridge-pass-77"))  # 그대로
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_profile_and_stats(self):
        today = timezone.localdate()
        for days in [-1, 0, 3, 4]:  # 어제(지남), 오늘, 3일 뒤, 4일 뒤 -> 오늘·3일 뒤만 임박
            Ingredient.objects.create(user=self.me, name="재료", expires_at=today + timedelta(days=days))
        Ingredient.objects.create(user=self.me, name="소금")  # 유통기한 없음
        Ingredient.objects.create(user=self.other, name="남의 재료", expires_at=today)
        recipe = Recipe.objects.create(source_id="1", title="두부구이")
        RecipeFavorite.objects.create(user=self.me, recipe=recipe)
        RecipeFavorite.objects.create(user=self.other, recipe=recipe)
        self.assertEqual(self.client.get("/api/me/").data, {
            "username": "me", "nickname": "me", "bio": "", "favorite_count": 1, "expiring_count": 2,
            "cooked_count": 0, "saved_ingredients_count": 0})

    def test_long_username_profile(self):
        self.client.force_authenticate(User.objects.create_user("b" * 30))  # 프로필 없이 만든 긴 아이디
        response = self.client.get("/api/me/")
        self.assertEqual((response.status_code, response.data["nickname"]), (200, "b" * 20))

    def test_update(self):
        response = self.client.patch("/api/me/", {"nickname": "냉장고요정", "bio": "자취 3년차", "username": "hacker"})
        self.assertEqual((response.data["nickname"], response.data["bio"]), ("냉장고요정", "자취 3년차"))
        self.assertEqual(User.objects.get(id=self.me.id).username, "me")  # 아이디는 못 바꾼다
        self.assertEqual(self.client.get("/api/me/").data["nickname"], "냉장고요정")
        self.assertEqual(self.client.patch("/api/me/", {"nickname": "가" * 21}).status_code, 400)
        self.assertEqual(self.client.put("/api/me/", {"nickname": "x"}).status_code, 405)

    def test_delete_account(self):
        Ingredient.objects.create(user=self.me, name="양파")
        Ingredient.objects.create(user=self.other, name="우유")
        self.client.get("/api/me/")
        self.assertEqual(self.client.delete("/api/me/", {"password": "틀림"}).status_code, 400)
        self.assertEqual(self.client.delete("/api/me/").status_code, 400)
        self.assertTrue(User.objects.filter(username="me").exists())
        self.assertEqual(self.client.delete("/api/me/", {"password": "fridge-pass-77"}).status_code, 204)
        self.assertFalse(User.objects.filter(username="me").exists())
        self.assertEqual(list(Ingredient.objects.values_list("name", flat=True)), ["우유"])  # 남의 데이터는 그대로

    def test_login_required(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get("/api/me/").status_code, 401)


class ShoppingSuggestionApiTests(APITestCase):
    def setUp(self):
        self.me = User.objects.create_user("me")
        self.other = User.objects.create_user("other")
        self.client.force_authenticate(self.me)
        self.recipes = {}
        for n, (title, names) in enumerate({
            "두부구이": ["두부", "양파", "간장"],
            "양파달걀볶음": ["달걀", "양파", "간장"],
            "오이무침": ["오이", "고춧가루"],
            "김치찌개": ["김치", "돼지고기"],
        }.items()):
            recipe = Recipe.objects.create(source_id=str(n), title=title)
            recipe.ingredients.bulk_create(RecipeIngredient(recipe=recipe, name=name) for name in names)
            self.recipes[title] = recipe

    def favorite(self, user, *titles):
        for title in titles:
            RecipeFavorite.objects.create(user=user, recipe=self.recipes[title])

    def test_missing_ingredients_from_favorites(self):
        self.favorite(self.me, "두부구이", "양파달걀볶음", "오이무침")
        self.favorite(self.other, "김치찌개")  # 남의 찜은 계산에 쓰지 않는다
        for name in ["간장", "계란"]:  # 계란은 레시피 쪽 이름(달걀)으로 맞춰서 뺀다
            Ingredient.objects.create(user=self.me, name=name)
        Ingredient.objects.create(user=self.other, name="양파")  # 남의 냉장고도 쓰지 않는다
        rows = self.client.get("/api/shopping-items/suggestions/").data
        self.assertEqual([(r["name"], len(r["recipes"])) for r in rows],
                         [("양파", 2), ("고춧가루", 1), ("두부", 1), ("오이", 1)])  # 여러 레시피에 쓰이는 재료 먼저
        self.assertEqual({r["title"] for r in rows[0]["recipes"]}, {"두부구이", "양파달걀볶음"})
        self.assertEqual(set(rows[0]["recipes"][0]), {"id", "title"})

    def test_no_favorites_is_empty(self):
        self.favorite(self.other, "두부구이")
        self.assertEqual(self.client.get("/api/shopping-items/suggestions/").data, [])
        ShoppingItem.objects.create(user=self.me, name="양파")
        self.assertEqual(self.client.get("/api/shopping-items/").data[0]["recipes"], [])

    def test_expired_ingredient_counts_as_missing(self):
        today = timezone.localdate()
        self.favorite(self.me, "양파달걀볶음")
        Ingredient.objects.create(user=self.me, name="양파", expires_at=today - timedelta(days=1))  # 지난 재료는 없는 것
        Ingredient.objects.create(user=self.me, name="달걀", expires_at=today)  # 오늘까지는 아직 있다
        Ingredient.objects.create(user=self.me, name="간장")  # 유통기한 없음도 있다
        rows = self.client.get("/api/shopping-items/suggestions/").data
        self.assertEqual([r["name"] for r in rows], ["양파"])

    def test_missing_ingredients_without_login(self):
        self.client.force_authenticate(None)  # 로그인하지 않고 브라우저에 저장된 찜·냉장고로 계산한다
        ids = f"{self.recipes['두부구이'].id},{self.recipes['양파달걀볶음'].id},{self.recipes['오이무침'].id}"
        rows = self.client.get("/api/missing-ingredients/", {"recipes": ids, "have": "간장, 계란"}).data
        self.assertEqual([(r["name"], len(r["recipes"])) for r in rows],
                         [("양파", 2), ("고춧가루", 1), ("두부", 1), ("오이", 1)])  # 계란=달걀, 여러 레시피에 쓰이는 재료 먼저
        self.assertEqual(set(rows[0]["recipes"][0]), {"id", "title"})

    def test_missing_ingredients_ignores_bad_input(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get("/api/missing-ingredients/").data, [])
        self.assertEqual(self.client.get("/api/missing-ingredients/", {"recipes": "abc,,-1,99999,²"}).data, [])
        rows = self.client.get("/api/missing-ingredients/", {"recipes": f"x,{self.recipes['김치찌개'].id}"}).data
        self.assertEqual([r["name"] for r in rows], ["김치", "돼지고기"])  # 숫자가 아닌 건 무시하고 냉장고 이름이 없으면 전부 부족

    def test_shopping_items_show_up_to_three_recipes(self):
        for n in range(4):
            recipe = Recipe.objects.create(source_id=f"x{n}", title=f"양파요리{n}")
            recipe.ingredients.create(name="양파")
            RecipeFavorite.objects.create(user=self.me, recipe=recipe)
        response = self.client.post("/api/shopping-items/", {"name": "다진 양파"})  # 정리된 이름 '양파'로 저장된다
        self.assertEqual(len(response.data["recipes"]), 3)
        ShoppingItem.objects.create(user=self.me, name="우유")
        rows = {r["name"]: r["recipes"] for r in self.client.get("/api/shopping-items/").data}
        self.assertEqual(len(rows["양파"]), 3)
        self.assertEqual(rows["우유"], [])

    def test_login_required(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get("/api/shopping-items/suggestions/").status_code, 401)


class CookedApiTests(APITestCase):
    def setUp(self):
        self.me = User.objects.create_user("me")
        self.other = User.objects.create_user("other")
        self.client.force_authenticate(self.me)
        self.recipe = Recipe.objects.create(source_id="1", title="양파달걀볶음")
        for name in ["달걀", "양파", "대파", "소금"]:
            self.recipe.ingredients.create(name=name)

    def cook(self):
        return self.client.post(f"/api/recipes/{self.recipe.id}/cooked/")

    def stats(self):
        data = self.client.get("/api/me/").data
        return data["cooked_count"], data["saved_ingredients_count"]

    def test_cooked_counts_fresh_fridge_ingredients(self):
        today = timezone.localdate()
        Ingredient.objects.create(user=self.me, name="계란", expires_at=today)  # 오늘까지면 아직 먹을 수 있다 (계란 = 달걀)
        Ingredient.objects.create(user=self.me, name="대파", expires_at=today + timedelta(days=3))  # 3일 뒤까지 센다
        Ingredient.objects.create(user=self.me, name="소금")  # 유통기한 없음은 아낀 게 아니다
        Ingredient.objects.create(user=self.me, name="마늘", expires_at=today + timedelta(days=4))  # 3일보다 많이 남으면 아직 임박이 아니다
        Ingredient.objects.create(user=self.me, name="양파", expires_at=today - timedelta(days=1))  # 지난 것은 아낀 게 아니다
        Ingredient.objects.create(user=self.me, name="감자")  # 레시피에 없는 재료
        Ingredient.objects.create(user=self.other, name="소금", expires_at=today)  # 남의 냉장고
        response = self.cook()
        self.assertEqual((response.status_code, response.data), (201, {"saved_ingredients": 2, "cooked_count": 1}))
        self.assertEqual(self.cook().data["cooked_count"], 2)  # 같은 레시피를 또 만들어도 센다
        self.assertEqual(self.stats(), (2, 4))
        self.assertEqual(RecipeCooked.objects.filter(user=self.me).count(), 2)

    def test_saved_ingredients_only_this_month(self):
        Ingredient.objects.create(user=self.me, name="양파", expires_at=timezone.localdate())
        self.cook()
        self.cook()
        last_month = timezone.localtime().replace(day=1, hour=0, minute=0) - timedelta(minutes=1)  # 지난달 마지막 날 23:59
        RecipeCooked.objects.filter(id=RecipeCooked.objects.first().id).update(cooked_at=last_month)
        self.assertEqual(self.stats(), (2, 1))  # 만든 요리는 전체, 아낀 재료는 이번 달만

    def test_only_my_records_and_errors(self):
        RecipeCooked.objects.create(user=self.other, recipe=self.recipe, saved_ingredients=3)
        self.assertEqual(self.stats(), (0, 0))
        self.assertEqual(self.client.post("/api/recipes/99999/cooked/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/recipes/{self.recipe.id}/cooked/").status_code, 405)
        self.client.force_authenticate(None)
        self.assertEqual(self.cook().status_code, 401)


class RecipeCardApiTests(APITestCase):
    def setUp(self):
        self.me = User.objects.create_user("me")
        self.other = User.objects.create_user("other")
        self.client.force_authenticate(self.me)
        self.kimchi = Recipe.objects.create(source_id="1", title="김치찌개", cuisine="한식", level="초보환영")
        for name in ["김치", "돼지고기"]:
            self.kimchi.ingredients.create(name=name)
        self.pasta = Recipe.objects.create(source_id="2", title="파스타", cuisine="양식")  # 식약처처럼 난이도 없음
        self.pasta.ingredients.create(name="스파게티면")
        self.plain = Recipe.objects.create(source_id="3", title="이름만")  # 기타, 재료·난이도 없음

    def rows(self, path="/api/recipes/"):
        return {r["id"]: r for r in self.client.get(path).data["results"]}

    def test_is_favorite_is_only_mine(self):
        RecipeFavorite.objects.create(user=self.other, recipe=self.kimchi)
        self.assertFalse(self.rows()[self.kimchi.id]["is_favorite"])  # 남이 찜한 것은 false
        self.client.post(f"/api/recipes/{self.pasta.id}/favorite/")
        self.client.post(f"/api/recipes/{self.pasta.id}/view/")
        Ingredient.objects.create(user=self.me, name="스파게티면")
        for path in ["/api/recipes/", "/api/favorites/", "/api/recent-recipes/", "/api/recommendations/"]:
            self.assertTrue(self.rows(path)[self.pasta.id]["is_favorite"], path)
        self.assertTrue(self.client.get(f"/api/recipes/{self.pasta.id}/").data["is_favorite"])  # 상세에도
        self.client.delete(f"/api/recipes/{self.pasta.id}/favorite/")
        self.assertFalse(self.rows()[self.pasta.id]["is_favorite"])

    def test_like_count_counts_only_likes(self):
        users = [User.objects.create_user(f"u{n}") for n in range(3)]
        for user, value in zip(users, [1, 1, -1]):
            RecipeReaction.objects.create(user=user, recipe=self.kimchi, value=value)
        row = self.rows()[self.kimchi.id]
        self.assertEqual((row["like_count"], row["like_score"]), (2, 1))  # 좋아요 2, 점수는 2 - 1
        self.assertEqual(self.rows()[self.pasta.id]["like_count"], 0)

    def test_tags(self):
        rows = self.rows()
        self.assertEqual(rows[self.kimchi.id]["tags"], ["한식", "김치", "초보환영"])  # 나라 + 첫 재료 + 난이도
        self.assertEqual(rows[self.pasta.id]["tags"], ["양식", "스파게티면"])  # 난이도가 없으면 뺀다
        self.assertEqual(rows[self.plain.id]["tags"], [])  # 기타·빈 값은 태그로 안 쓴다
        self.assertEqual(rows[self.pasta.id]["level"], "")  # 빈 값은 null 이 아니라 ""

    def test_query_count_does_not_grow(self):
        for n in range(10):
            recipe = Recipe.objects.create(source_id=f"x{n}", title=f"요리{n}", cuisine="한식")
            recipe.ingredients.create(name="양파")
            RecipeFavorite.objects.create(user=self.me, recipe=recipe)
        with self.assertNumQueries(3):  # 개수 1번 + 레시피 1번 + 재료 1번, 레시피 수와 상관없이
            self.client.get("/api/recipes/")


class PaginationApiTests(APITestCase):
    def setUp(self):
        self.me = User.objects.create_user("me")
        self.client.force_authenticate(self.me)
        self.recipes = [Recipe.objects.create(source_id=str(n), title=f"요리{n:02}", cuisine="한식" if n % 2 else "양식")
                        for n in range(25)]

    def get(self, path, **params):
        response = self.client.get(path, params)
        self.assertEqual(response.status_code, 200, (path, params))
        return response.data

    def ids(self, path, **params):
        return [r["id"] for r in self.get(path, **params)["results"]]

    def test_recipe_pages(self):
        first = self.get("/api/recipes/")
        self.assertEqual((first["count"], len(first["results"]), first["previous"]), (25, 12, None))  # 기본 12개
        self.assertIn("page=2", first["next"])
        last = self.get("/api/recipes/", page=3)
        self.assertEqual((len(last["results"]), last["next"]), (1, None))  # 마지막 쪽
        pages = [self.ids("/api/recipes/", page=p, page_size=4) for p in range(1, 8)]
        self.assertEqual(sum(pages, []), [r.id for r in self.recipes])  # 쪽을 이어 붙이면 빠짐·겹침 없음
        self.assertEqual(len(self.ids("/api/recipes/", page_size=100)), 25)  # 최대 50 (25개뿐이라 전부)
        self.assertEqual(len(self.ids("/api/recipes/", page_size=50)), 25)
        for page in [4, 0, "x"]:
            self.assertEqual(self.client.get("/api/recipes/", {"page": page}).status_code, 404, page)

    def test_pages_with_ordering_and_cuisine(self):
        for n, recipe in enumerate(self.recipes[:6]):
            RecipeReaction.objects.create(user=self.me, recipe=recipe, value=1 if n % 3 else -1)
        params = {"ordering": "-like_score", "cuisine": "한식", "page_size": 5}
        everything = self.ids("/api/recipes/", **{**params, "page_size": 50})
        pages = sum((self.ids("/api/recipes/", page=p, **params) for p in [1, 2, 3]), [])
        self.assertEqual(pages, everything)
        self.assertEqual(len(pages), 12)
        self.assertEqual(self.client.get("/api/recipes/", {**params, "page": 4}).status_code, 404)

    def test_favorite_and_recent_pages(self):
        for recipe in self.recipes:
            self.client.post(f"/api/recipes/{recipe.id}/favorite/")
            self.client.post(f"/api/recipes/{recipe.id}/view/")
        favorites = self.get("/api/favorites/", page_size=10)
        self.assertEqual((favorites["count"], len(favorites["results"])), (25, 10))
        self.assertEqual(favorites["results"][0]["id"], self.recipes[-1].id)  # 최근 찜한 순
        recent = self.get("/api/recent-recipes/", page_size=8)
        self.assertEqual(recent["count"], 20)  # 최근 본 목록은 20개까지만
        pages = sum((self.ids("/api/recent-recipes/", page=p, page_size=8) for p in [1, 2, 3]), [])
        self.assertEqual(pages, [r.id for r in reversed(self.recipes[5:])])
        self.assertEqual(self.client.get("/api/recent-recipes/", {"page": 4, "page_size": 8}).status_code, 404)


class RecommendationApiTests(APITestCase):
    def setUp(self):
        self.me = User.objects.create_user("me")
        self.other = User.objects.create_user("other")
        self.client.force_authenticate(self.me)
        recipes = {
            "달걀말이": ["달걀", "대파", "소금"],
            "양파달걀볶음": ["달걀", "양파", "소금"],
            "양파볶음": ["양파", "식용유"],
            "피망잡채": ["양파", "피망", "당면", "간장"],
            "김치찌개": ["김치", "돼지고기"],
        }
        self.recipes = {}
        for n, (title, names) in enumerate(recipes.items()):
            recipe = Recipe.objects.create(source_id=str(n), title=title)
            recipe.ingredients.bulk_create(RecipeIngredient(recipe=recipe, name=name) for name in names)
            self.recipes[title] = recipe

    def get(self, **params):
        response = self.client.get("/api/recommendations/", params)
        self.assertEqual(response.status_code, 200)
        return response.data

    def titles(self, **params):
        return [r["title"] for r in self.get(**params)["results"]]

    def test_expired_ingredient_is_not_counted(self):
        today = timezone.localdate()
        Ingredient.objects.create(user=self.me, name="양파", expires_at=today - timedelta(days=1))  # 지난 재료는 없는 것
        Ingredient.objects.create(user=self.me, name="식용유", expires_at=today)
        rows = {r["title"]: r["match_count"] for r in self.get()["results"]}
        self.assertEqual(rows, {"양파볶음": 1})  # 지난 양파는 세지 않아서 식용유가 든 레시피만 나온다

    def test_order_by_overlap_then_like_score(self):
        for name in ["계란", "양파", "소금"]:  # 계란은 레시피 쪽 이름(달걀)으로 맞춰서 비교
            Ingredient.objects.create(user=self.me, name=name)
        Ingredient.objects.create(user=self.other, name="김치")  # 남의 냉장고는 쓰지 않는다
        RecipeReaction.objects.create(user=self.other, recipe=self.recipes["피망잡채"], value=1)
        rows = self.get()["results"]
        self.assertEqual([(r["title"], r["match_count"]) for r in rows], [
            ("양파달걀볶음", 3), ("달걀말이", 2), ("피망잡채", 1), ("양파볶음", 1)])  # 1개끼리는 좋아요 점수 순
        self.assertEqual((rows[1]["matched"], rows[1]["missing"]), (["달걀", "소금"], ["대파"]))
        self.assertEqual(rows[2]["like_score"], 1)  # 피망잡채는 부족한 재료가 더 많아도 좋아요 점수가 앞선다
        self.assertIn("ingredients", rows[0])  # 레시피 목록과 같은 모양

    def test_ingredients_param_and_exclude(self):
        Ingredient.objects.create(user=self.me, name="김치")  # 입력한 재료가 있으면 냉장고는 안 본다
        # 모두 1개씩 겹치면 부족한 재료가 적은 순: 양파볶음(1) < 달걀말이·양파달걀볶음(2, id 순) < 피망잡채(3)
        self.assertEqual(self.titles(ingredients="양파, 다진 대파"), ["양파볶음", "달걀말이", "양파달걀볶음", "피망잡채"])
        self.assertEqual(self.titles(ingredients="양파", exclude="피망,달걀"), ["양파볶음"])
        self.assertEqual(self.titles(exclude="돼지고기"), [])  # 냉장고 김치만 겹치던 김치찌개가 빠짐

    def test_expiring(self):
        today = timezone.localdate()
        Ingredient.objects.create(user=self.me, name="양파", expires_at=today + timedelta(days=10))
        Ingredient.objects.create(user=self.me, name="대파", expires_at=today + timedelta(days=1))
        Ingredient.objects.create(user=self.me, name="달걀", expires_at=today - timedelta(days=1))  # 이미 지남
        self.assertEqual(self.titles(expiring=1), ["달걀말이"])
        self.assertEqual(len(self.titles()), 4)  # expiring 없이 부르면 냉장고 재료 전부

    def test_empty_and_paging(self):
        self.assertEqual(self.get(), {"count": 0, "next": None, "previous": None, "results": []})  # 냉장고가 비면 빈 목록
        data = self.get(ingredients="양파,달걀,소금", page_size=2)
        self.assertEqual((data["count"], len(data["results"])), (4, 2))
        page2 = self.get(ingredients="양파,달걀,소금", page_size=2, page=2)
        self.assertEqual([r["title"] for r in data["results"] + page2["results"]],
                         ["양파달걀볶음", "달걀말이", "양파볶음", "피망잡채"])  # 쪽을 넘겨도 순서가 이어진다
        self.assertIsNone(page2["next"])
        self.assertEqual(self.client.get("/api/recommendations/", {"ingredients": "양파", "page": 9}).status_code, 404)
        self.assertEqual(len(self.get(ingredients="양파", page_size=999)["results"]), 3)  # 너무 큰 값을 보내도 오류 없이 최대 50개로 자른다
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get("/api/recommendations/").status_code, 401)


class SurveyApiTests(APITestCase):
    def setUp(self):
        self.me = User.objects.create_user("me")
        self.client.force_authenticate(self.me)

    def test_answer_and_change(self):
        self.assertEqual(self.client.get("/api/survey/").status_code, 404)  # 아직 안 했으면 404
        answers = {"experience": 2, "knife": 1, "time": 1}
        self.assertEqual(self.client.put("/api/survey/", answers).data, {**answers, "level": "보통"})
        self.assertEqual(self.client.put("/api/survey/", {**answers, "knife": 3, "time": 2}).data["level"], "어려움")  # 2+3+2=7점
        self.assertEqual(Survey.objects.count(), 1)  # 다시 답하면 새로 만들지 않고 바꾼다
        self.assertEqual(self.client.get("/api/survey/").data["knife"], 3)

    def test_invalid(self):
        self.assertEqual(self.client.put("/api/survey/", {"experience": 4, "knife": 0, "time": 0}).status_code, 400)
        self.assertEqual(self.client.put("/api/survey/", {"experience": 0}).status_code, 400)  # 빠진 답
        self.assertEqual(self.client.patch("/api/survey/", {"experience": 0}).status_code, 405)
        self.assertFalse(Survey.objects.exists())
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get("/api/survey/").status_code, 401)

    def test_options_has_choices_before_survey(self):
        actions = self.client.options("/api/survey/").data["actions"]["PUT"]  # 설문 전에도 보기 목록이 온다
        self.assertEqual(actions["experience"]["label"], "요리를 얼마나 해봤나요?")
        self.assertEqual([c["value"] for c in actions["time"]["choices"]], [3, 2, 1, 0])
        self.assertEqual(actions["knife"]["choices"][0]["display_name"], "완전 사무라이에요")
        self.assertFalse(Survey.objects.exists())  # OPTIONS 만 불러서는 설문이 생기지 않는다
        self.assertEqual(self.client.get("/api/survey/").status_code, 404)

    def test_level_boundaries(self):
        for score, level in [(0, "쉬움"), (3, "쉬움"), (4, "보통"), (6, "보통"), (7, "어려움"), (9, "어려움")]:
            experience = min(score, 3)
            knife = min(score - experience, 3)
            survey = Survey(experience=experience, knife=knife, time=score - experience - knife)
            self.assertEqual(survey.level, level, score)

    def test_recommendations_follow_level(self):
        for n, level in enumerate(Survey.LEVELS):
            recipe = Recipe.objects.create(source_id=str(n), title=level, level=level)
            RecipeIngredient.objects.create(recipe=recipe, name="양파")

        def titles():
            return [r["title"] for r in self.client.get("/api/recommendations/", {"ingredients": "양파"}).data["results"]]

        self.assertEqual(titles(), ["쉬움", "보통", "어려움"])  # 설문 전에는 전부
        Survey.objects.create(user=self.me, experience=0, knife=1, time=0)
        self.assertEqual(titles(), ["쉬움"])
        Survey.objects.filter(user=self.me).update(experience=3)
        self.assertEqual(titles(), ["쉬움", "보통"])
        other = User.objects.create_user("other")
        Survey.objects.create(user=other, experience=3, knife=3, time=3)  # 남의 설문은 내 추천에 영향 없음
        self.assertEqual(titles(), ["쉬움", "보통"])
