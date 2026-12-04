from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from .models import Ingredient, ShoppingItem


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

    def test_delete_is_not_offered(self):
        item = ShoppingItem.objects.create(user=self.me, name="대파")
        self.assertEqual(self.client.delete(f"/api/shopping-items/{item.id}/").status_code, 405)

    def test_other_users_item_is_404(self):
        item = ShoppingItem.objects.create(user=self.other, name="우유")
        self.assertEqual(self.client.get("/api/shopping-items/").data, [])
        self.assertEqual(self.client.patch(f"/api/shopping-items/{item.id}/", {"checked": True}).status_code, 404)
        item.refresh_from_db()
        self.assertFalse(item.checked)
