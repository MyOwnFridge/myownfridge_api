from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

EXPIRING_DAYS = 3  # 오늘부터 3일 안에 유통기한이 끝나는 재료를 "임박"으로 본다 (이미 지난 것은 빼고)
SAVED_DAYS = 7  # "만들었어요"를 누를 때 유통기한이 오늘~7일 뒤인 재료를 쓰면 아낀 재료로 센다 (프론트 "유통기한 임박"과 같은 7일)


def fresh_ingredients(ingredients):
    """아직 쓸 수 있는 재료만 고른다 (유통기한이 없거나 오늘 이후). 유통기한이 지난 재료는 냉장고에 없는 것으로 본다"""
    return ingredients.filter(Q(expires_at__isnull=True) | Q(expires_at__gte=timezone.localdate()))


def expiring_soon(ingredients):
    """재료 목록에서 임박 재료만 고른다. 마이페이지 통계와 추천이 같이 쓴다"""
    today = timezone.localdate()
    return ingredients.filter(expires_at__range=(today, today + timedelta(days=EXPIRING_DAYS)))


class Ingredient(models.Model):
    """사용자가 냉장고에 가진 재료"""

    STORAGE_CHOICES = [("냉장", "냉장"), ("냉동", "냉동"), ("실온", "실온")]  # (저장되는 값, 화면에 보이는 값)
    CATEGORY_CHOICES = [(c, c) for c in ["채소", "육류·해산물", "유제품·계란", "양념·소스", "기타"]]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField("재료명", max_length=50)
    quantity = models.DecimalField(
        "수량", max_digits=8, decimal_places=2, default=1, validators=[MinValueValidator(0)]
    )
    unit = models.CharField("단위", max_length=10, blank=True)
    expires_at = models.DateField("유통기한", null=True, blank=True)  # 소금처럼 없는 재료는 비워 둔다
    storage = models.CharField("보관", max_length=2, choices=STORAGE_CHOICES, default="냉장")
    category = models.CharField("종류", max_length=10, choices=CATEGORY_CHOICES, default="기타")
    created_at = models.DateTimeField("등록 시각", auto_now_add=True)

    class Meta:
        # 유통기한 가까운 순, 유통기한이 없는 재료는 맨 뒤
        ordering = [models.F("expires_at").asc(nulls_last=True), "id"]

    def __str__(self):
        return self.name


class ShoppingItem(models.Model):
    """장보기 목록"""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField("재료명", max_length=50)
    # 재료(Ingredient)와 같은 모양. 다만 살 것이 0개일 수는 없어서 0 이하는 받지 않는다
    quantity = models.DecimalField(
        "수량", max_digits=8, decimal_places=2, default=1, validators=[MinValueValidator(Decimal("0.01"))]
    )
    unit = models.CharField("단위", max_length=10, blank=True)
    checked = models.BooleanField("담음", default=False)  # 화면의 "담기"는 true, 담은 목록에서 X 는 false
    created_at = models.DateTimeField("등록 시각", auto_now_add=True)

    class Meta:
        ordering = ["checked", "id"]

    def __str__(self):
        return self.name


class Recipe(models.Model):
    """공공 API(식약처, 농식품부)에서 가져온 레시피. import_recipes 명령으로 채운다"""

    CUISINE_CHOICES = [(c, c) for c in ["한식", "양식", "일식", "기타"]]

    source_id = models.CharField("원본 번호", max_length=20, unique=True)  # 식약처 레시피 번호(RCP_SEQ)
    title = models.CharField("요리명", max_length=100)
    category = models.CharField("종류", max_length=20, blank=True)  # 반찬·국&찌개 같은 요리 종류
    cuisine = models.CharField("나라", max_length=2, choices=CUISINE_CHOICES, default="기타")
    method = models.CharField("조리법", max_length=20, blank=True)
    image_url = models.URLField("사진", blank=True)  # 농식품부 레시피는 사진이 없다
    calories = models.CharField("열량(kcal)", max_length=20, blank=True)
    # 난이도는 recipe_picks.py 에서 정한다. 시간·분량·요약은 식약처 원본에 없어 비어 있다
    cooking_time = models.CharField("조리 시간", max_length=20, blank=True)
    level = models.CharField("난이도", max_length=20, blank=True)
    servings = models.CharField("분량", max_length=20, blank=True)
    summary = models.TextField("요약 설명", blank=True)
    ingredients_text = models.TextField("재료 원문", blank=True)
    steps = models.JSONField("조리 순서", default=list)
    tip = models.TextField("조리 팁", blank=True)
    view_count = models.PositiveIntegerField("조회수", default=0)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.title


class RecipeIngredient(models.Model):
    """레시피에 필요한 재료 하나. name은 '다진 마늘'→'마늘'처럼 정리된 이름"""

    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name="ingredients")
    name = models.CharField("재료명", max_length=50, db_index=True)
    amount = models.CharField("양", max_length=200, blank=True)

    def __str__(self):
        return f"{self.name} {self.amount}"


class RecipeFavorite(models.Model):
    """사용자가 찜한 레시피. 마이페이지 "저장한 레시피"에 모아 보여 준다"""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name="favorites")
    created_at = models.DateTimeField("찜한 시각", auto_now_add=True)

    class Meta:
        # 한 사람이 같은 레시피를 두 번 찜할 수 없다
        constraints = [models.UniqueConstraint(fields=["user", "recipe"], name="unique_recipe_favorite")]

    def __str__(self):
        return f"{self.user} - {self.recipe}"


class RecipeView(models.Model):
    """사용자가 본 레시피. 마이페이지 "최근 본 레시피"에 쓴다. 같은 레시피를 다시 보면 시간만 바뀐다"""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name="views")
    viewed_at = models.DateTimeField("본 시각", auto_now=True)  # 저장할 때마다 지금 시각으로 바뀐다

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "recipe"], name="unique_recipe_view")]

    def __str__(self):
        return f"{self.user} - {self.recipe}"


class RecipeReaction(models.Model):
    """레시피 좋아요(1)·싫어요(-1). 한 사람은 레시피 하나에 반응을 하나만 남긴다. 점수 = 합계"""

    VALUE_CHOICES = [(1, "좋아요"), (-1, "싫어요")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name="reactions")
    value = models.SmallIntegerField("반응", choices=VALUE_CHOICES)
    created_at = models.DateTimeField("누른 시각", auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "recipe"], name="unique_recipe_reaction")]

    def __str__(self):
        return f"{self.user} - {self.recipe} ({self.value})"


class RecipeCooked(models.Model):
    """"만들었어요" 기록. 같은 레시피를 여러 번 만들 수 있어 중복을 허용한다.
    saved_ingredients: 누른 순간 내 냉장고에 있던(유통기한 안 지난) 이 레시피 재료 수 = 아낀 재료"""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name="cooked")
    saved_ingredients = models.PositiveSmallIntegerField("아낀 재료 수", default=0)
    cooked_at = models.DateTimeField("만든 시각", auto_now_add=True)

    def __str__(self):
        return f"{self.user} - {self.recipe}"


class Profile(models.Model):
    """마이페이지 프로필. 처음 /api/me/ 를 부를 때 아이디를 닉네임으로 해서 만든다"""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    nickname = models.CharField("닉네임", max_length=20, blank=True)
    bio = models.CharField("한 줄 소개", max_length=100, blank=True)

    def __str__(self):
        return self.nickname or str(self.user)


class Survey(models.Model):
    """요리 수준 설문. 답은 0~3점(보기 순서상 위가 3점)이고, 세 답을 더한 점수로 추천할 난이도를 정한다"""

    EXPERIENCE_CHOICES = [
        (3, "완전 요리사에요"), (2, "그래도 음식좀 한다는 소리 들어봤어요"),
        (1, "요리를 해본 경험을 한 손으로 표시할 수 있어요"), (0, "완전 처음이에요"),
    ]
    KNIFE_CHOICES = [(3, "완전 사무라이에요"), (2, "칼질 좀 잘한다는 소리 들어봤어요"), (1, "가위정도는 쓸 줄 알아요"), (0, "완전 처음이에요")]
    TIME_CHOICES = [(3, "1시간 이상"), (2, "40분 이하"), (1, "30분 이하"), (0, "20분 이하")]
    LEVELS = ["쉬움", "보통", "어려움"]  # recipe_picks.py 의 난이도

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="survey")
    experience = models.PositiveSmallIntegerField("요리를 얼마나 해봤나요?", choices=EXPERIENCE_CHOICES)
    knife = models.PositiveSmallIntegerField("재료들을 손질할 줄 아나요?", choices=KNIFE_CHOICES)
    time = models.PositiveSmallIntegerField("어느정도의 조리시간을 생각하고 있나요?", choices=TIME_CHOICES)
    updated_at = models.DateTimeField("답한 시각", auto_now=True)

    @property
    def level(self):
        """0~3점 쉬움, 4~6점 보통, 7~9점 어려움. 레시피에 조리 시간이 비어 있어 시간 답도 점수에 넣는다"""
        score = self.experience + self.knife + self.time
        return self.LEVELS[max(score - 1, 0) // 3]

    def __str__(self):
        return f"{self.user} - {self.level}"
