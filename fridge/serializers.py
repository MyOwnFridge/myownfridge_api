"""시리얼라이저: DB 데이터를 JSON으로 바꾸고, 받은 JSON이 올바른지 검사한다"""
from rest_framework import serializers

from .models import Ingredient


class IngredientSerializer(serializers.ModelSerializer):
    class Meta:
        model = Ingredient
        fields = ["id", "name", "quantity", "unit", "expires_at", "storage", "created_at"]
