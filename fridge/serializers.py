"""시리얼라이저: DB 데이터를 JSON으로 바꾸고, 받은 JSON이 올바른지 검사한다"""
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework import serializers

from .models import Ingredient, Profile, Recipe, RecipeIngredient, ShoppingItem, Survey, expiring_soon
from .recipe_parser import normalize


class IngredientSerializer(serializers.ModelSerializer):
    class Meta:
        model = Ingredient
        fields = ["id", "name", "quantity", "unit", "expires_at", "storage", "category", "created_at"]
        # 수량을 "2.50" 같은 글자가 아니라 2.5 같은 숫자로 응답한다
        extra_kwargs = {"quantity": {"coerce_to_string": False}}


class ShoppingItemSerializer(serializers.ModelSerializer):
    recipes = serializers.SerializerMethodField()  # 활용 가능한 레시피 (내 찜 기준, 최대 3개)

    class Meta:
        model = ShoppingItem
        fields = ["id", "name", "quantity", "unit", "checked", "recipes", "created_at"]
        extra_kwargs = {"quantity": {"coerce_to_string": False}}  # 재료와 같이 "2.00" 이 아니라 2.0 으로

    def validate_name(self, value):
        # 레시피 재료·부족한 재료(suggestions)와 같은 이름으로 저장한다 ('계란' -> '달걀', '다진 마늘' -> '마늘')
        # 그래야 화면에서 이미 목록에 있는 재료인지 이름만 보고 알 수 있다
        name = normalize(value)
        if not name:  # "." "-" 처럼 기호만 보내면 정리 후 빈 이름이 된다
            raise serializers.ValidationError("재료 이름을 입력해 주세요.")
        # 레시피 재료에 있는 이름일 때만 바꾼다. 없으면 띄어쓰기를 살린 원래 이름 ('양파 큰것' 이 '양파큰것' 이 되지 않게)
        return name if RecipeIngredient.objects.filter(name=name).exists() else " ".join(value.split())

    def get_recipes(self, item):
        return self.context.get("recipes", {}).get(normalize(item.name), [])[:3]


class RecipeIngredientSerializer(serializers.ModelSerializer):
    class Meta:
        model = RecipeIngredient
        fields = ["name", "amount"]


class RecipeListSerializer(serializers.ModelSerializer):
    ingredients = RecipeIngredientSerializer(many=True)
    # 아래 두 값은 views.with_reactions 가 레시피를 읽을 때 같이 계산해 붙인다
    like_score = serializers.IntegerField(read_only=True)  # 좋아요 수 - 싫어요 수
    like_count = serializers.IntegerField(read_only=True)  # 좋아요 수만
    my_reaction = serializers.IntegerField(read_only=True, allow_null=True)  # 내 반응 1, -1, 없으면 null
    is_favorite = serializers.BooleanField(read_only=True)  # 내가 찜했는지
    tags = serializers.SerializerMethodField()

    class Meta:
        model = Recipe
        fields = [
            "id", "title", "image_url", "category", "cuisine", "cooking_time", "level", "view_count",
            "like_score", "like_count", "my_reaction", "is_favorite", "tags", "ingredients",
        ]

    def get_tags(self, recipe):
        """["한식", "김치", "초보환영"] = 나라 + 첫 번째 재료 + 난이도. 비었거나 기타인 값은 뺀다"""
        first = next(iter(recipe.ingredients.all()), None)  # 미리 읽어 둔 재료에서 고른다 (쿼리 추가 없음)
        return [tag for tag in [recipe.cuisine, first and first.name, recipe.level] if tag and tag != "기타"]


class RecipeDetailSerializer(RecipeListSerializer):
    """목록에 나오는 칸(점수·내 반응 포함)에 조리 순서 등 상세 칸을 더한다"""

    class Meta:
        model = Recipe
        fields = RecipeListSerializer.Meta.fields + [
            "method", "calories", "servings", "summary", "ingredients_text", "steps", "tip",
        ]


class RecommendationSerializer(RecipeListSerializer):
    """레시피 목록 모양에 matched(겹치는 재료), missing(부족한 재료), match_count 를 더한다.
    context["have"] 에 정리된 내 재료 이름 집합이 들어온다"""

    matched = serializers.SerializerMethodField()
    missing = serializers.SerializerMethodField()
    match_count = serializers.IntegerField(read_only=True)

    class Meta(RecipeListSerializer.Meta):
        fields = RecipeListSerializer.Meta.fields + ["matched", "missing", "match_count"]

    def get_matched(self, recipe):
        return [i.name for i in recipe.ingredients.all() if i.name in self.context["have"]]

    def get_missing(self, recipe):
        return [i.name for i in recipe.ingredients.all() if i.name not in self.context["have"]]


class ReactionSerializer(serializers.Serializer):
    value = serializers.ChoiceField(choices=[1, -1])  # 1=좋아요, -1=싫어요. 다른 값은 400


class ProfileSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", read_only=True)
    favorite_count = serializers.SerializerMethodField()  # 저장한 레시피 수
    expiring_count = serializers.SerializerMethodField()  # 임박 재료 수
    cooked_count = serializers.SerializerMethodField()  # 만든 요리 ("만들었어요" 누른 횟수, 전체 기간)
    saved_ingredients_count = serializers.SerializerMethodField()  # 이번 달 아낀 재료

    class Meta:
        model = Profile
        fields = ["username", "nickname", "bio", "favorite_count", "expiring_count",
                  "cooked_count", "saved_ingredients_count"]

    def get_cooked_count(self, profile):
        return profile.user.recipecooked_set.count()

    def get_saved_ingredients_count(self, profile):
        month_start = timezone.localdate().replace(day=1)  # 한국 시간 기준 이번 달 1일부터
        records = profile.user.recipecooked_set.filter(cooked_at__date__gte=month_start)
        return records.aggregate(total=Sum("saved_ingredients"))["total"] or 0

    def get_favorite_count(self, profile):
        return profile.user.recipefavorite_set.count()

    def get_expiring_count(self, profile):
        return expiring_soon(profile.user.ingredient_set).count()


class SurveySerializer(serializers.ModelSerializer):
    level = serializers.CharField(read_only=True)  # 세 답으로 정한 추천 난이도

    class Meta:
        model = Survey
        fields = ["experience", "knife", "time", "level"]  # 답은 0~3 숫자. 다른 값이나 빠진 답은 400


class PasswordChangeSerializer(serializers.Serializer):
    """비밀번호 변경. 지금 비밀번호가 맞아야 하고, 새 비밀번호는 회원가입과 같은 규칙으로 검사한다"""

    old_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True)

    def validate_old_password(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("비밀번호가 맞지 않습니다.")
        return value

    def validate(self, attrs):
        try:  # 너무 짧거나 흔하거나 아이디와 비슷하면 거절 (회원가입과 같은 규칙)
            validate_password(attrs["new_password"], self.context["request"].user)
        except DjangoValidationError as error:
            raise serializers.ValidationError({"new_password": error.messages})
        return attrs


class SignupSerializer(serializers.ModelSerializer):
    # 비밀번호는 받기만 하고 응답에는 넣지 않는다. 너무 짧거나 흔하거나 아이디와 비슷하면 거절한다(validate)
    password = serializers.CharField(write_only=True)
    # 닉네임은 안 보내도 된다. 안 보내면 마이페이지처럼 아이디를 닉네임으로 쓴다
    nickname = serializers.CharField(write_only=True, required=False, allow_blank=True, max_length=20)

    class Meta:
        model = User
        fields = ["id", "username", "password", "nickname"]  # 같은 아이디가 이미 있으면 자동으로 거절된다

    def validate_username(self, value):
        # 저장할 때 전각 ｋｉｍ 이 kim 으로 바뀌므로, 바뀐 모양으로 한 번 더 중복을 본다 (중복확인 API도 이걸 쓴다)
        value = User.normalize_username(value)
        if User.objects.filter(username=value).exists():
            raise serializers.ValidationError(User._meta.get_field("username").error_messages["unique"])
        return value

    def validate(self, attrs):
        # 아이디와 비슷한 비밀번호를 막으려면 검사할 때 아이디를 같이 알려 줘야 한다
        try:
            validate_password(attrs["password"], User(username=attrs["username"]))
        except DjangoValidationError as error:
            raise serializers.ValidationError({"password": error.messages})
        return attrs

    def create(self, validated_data):
        nickname = validated_data.pop("nickname", "")
        with transaction.atomic():  # 프로필 저장이 실패하면 계정도 만들지 않는다
            user = User.objects.create_user(**validated_data)  # 비밀번호를 그대로 두지 않고 해시로 바꿔 저장
            Profile.objects.create(user=user, nickname=nickname or user.username[:20])  # 닉네임은 20자까지
        return user
