from django.contrib import admin

from .models import (
    Ingredient, Profile, Recipe, RecipeCooked, RecipeFavorite, RecipeIngredient, RecipeReaction, RecipeView,
    ShoppingItem, Survey,
)

admin.site.register([Ingredient, ShoppingItem, Profile, Survey])


class RecipeIngredientInline(admin.TabularInline):
    model = RecipeIngredient
    extra = 0


@admin.register(Recipe)
class RecipeAdmin(admin.ModelAdmin):
    list_display = ["title", "cuisine", "category", "cooking_time", "view_count"]
    list_filter = ["cuisine"]
    search_fields = ["title"]
    inlines = [RecipeIngredientInline]  # 레시피 화면 안에서 재료도 같이 보기


@admin.register(RecipeFavorite)
class RecipeFavoriteAdmin(admin.ModelAdmin):
    list_display = ["user", "recipe", "created_at"]
    raw_id_fields = ["recipe"]  # 레시피 1,600여 개를 선택 목록으로 펼치지 않고 번호로 고른다


@admin.register(RecipeView)
class RecipeViewAdmin(RecipeFavoriteAdmin):
    list_display = ["user", "recipe", "viewed_at"]


@admin.register(RecipeReaction)
class RecipeReactionAdmin(RecipeFavoriteAdmin):
    list_display = ["user", "recipe", "value"]


@admin.register(RecipeCooked)
class RecipeCookedAdmin(RecipeFavoriteAdmin):
    list_display = ["user", "recipe", "saved_ingredients", "cooked_at"]
