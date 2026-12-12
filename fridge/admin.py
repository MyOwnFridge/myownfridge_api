from django.contrib import admin

from .models import (
    Ingredient, Profile, Recipe, RecipeCooked, RecipeFavorite, RecipeIngredient, RecipeReaction, RecipeView,
    ShoppingItem, Survey,
)

admin.site.register([Ingredient, ShoppingItem, Profile, Survey])


class RecipeIngredientInline(admin.TabularInline):
    model = RecipeIngredient
    extra = 0


# 찜·최근 본·좋아요·만들었어요는 DB 표는 따로 두고(규칙이 다르다), 관리자 화면에서만 레시피 안에 모아 본다
class RecipeFavoriteInline(admin.TabularInline):
    model = RecipeFavorite
    extra = 0
    readonly_fields = ["created_at"]


class RecipeViewInline(admin.TabularInline):
    model = RecipeView
    extra = 0
    readonly_fields = ["viewed_at"]


class RecipeReactionInline(admin.TabularInline):
    model = RecipeReaction
    extra = 0
    readonly_fields = ["created_at"]


class RecipeCookedInline(admin.TabularInline):
    model = RecipeCooked
    extra = 0
    readonly_fields = ["cooked_at"]


@admin.register(Recipe)
class RecipeAdmin(admin.ModelAdmin):
    list_display = ["title", "cuisine", "category", "cooking_time", "view_count"]
    list_filter = ["cuisine"]
    search_fields = ["title"]
    # 레시피 화면 안에서 재료와 찜·최근 본·좋아요·만들었어요 기록도 같이 보기
    inlines = [RecipeIngredientInline, RecipeFavoriteInline, RecipeViewInline, RecipeReactionInline, RecipeCookedInline]
