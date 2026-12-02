from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class Ingredient(models.Model):
    """사용자가 냉장고에 가진 재료"""

    STORAGE_CHOICES = [("냉장", "냉장"), ("냉동", "냉동"), ("실온", "실온")]  # (저장되는 값, 화면에 보이는 값)

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField("재료명", max_length=50)
    quantity = models.DecimalField(
        "수량", max_digits=8, decimal_places=2, default=1, validators=[MinValueValidator(0)]
    )
    unit = models.CharField("단위", max_length=10, blank=True)
    expires_at = models.DateField("유통기한", null=True, blank=True)  # 소금처럼 없는 재료는 비워 둔다
    storage = models.CharField("보관", max_length=2, choices=STORAGE_CHOICES, default="냉장")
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
    checked = models.BooleanField("구매 완료", default=False)
    created_at = models.DateTimeField("등록 시각", auto_now_add=True)

    class Meta:
        ordering = ["checked", "id"]

    def __str__(self):
        return self.name
