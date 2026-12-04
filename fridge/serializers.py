"""시리얼라이저: DB 데이터를 JSON으로 바꾸고, 받은 JSON이 올바른지 검사한다"""
from rest_framework import serializers

from .models import Ingredient, Recipe, RecipeIngredient, ShoppingItem


class IngredientSerializer(serializers.ModelSerializer):
    class Meta:
        model = Ingredient
        fields = ["id", "name", "quantity", "unit", "expires_at", "storage", "created_at"]
        # 수량을 "2.50" 같은 글자가 아니라 2.5 같은 숫자로 응답한다
        extra_kwargs = {"quantity": {"coerce_to_string": False}}


class ShoppingItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = ShoppingItem
        fields = ["id", "name", "checked", "created_at"]


class RecipeIngredientSerializer(serializers.ModelSerializer):
    class Meta:
        model = RecipeIngredient
        fields = ["name", "amount"]


class RecipeListSerializer(serializers.ModelSerializer):
    ingredients = RecipeIngredientSerializer(many=True)

    class Meta:
        model = Recipe
        fields = ["id", "title", "image_url", "category", "cooking_time", "level", "ingredients"]


class RecipeDetailSerializer(serializers.ModelSerializer):
    ingredients = RecipeIngredientSerializer(many=True)

    class Meta:
        model = Recipe
        fields = RecipeListSerializer.Meta.fields + [
            "method", "calories", "servings", "summary", "ingredients_text", "steps", "tip",
        ]
