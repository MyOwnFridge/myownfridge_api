from django.contrib import admin

from .models import (
    Ingredient, Profile, Recipe, RecipeFavorite, RecipeIngredient, RecipeReaction, RecipeView, ShoppingItem,
)

admin.site.register([Ingredient, ShoppingItem, Profile])


class RecipeIngredientInline(admin.TabularInline):
    model = RecipeIngredient
    extra = 0


@admin.register(Recipe)
class RecipeAdmin(admin.ModelAdmin):
    list_display = ["title", "cuisine", "category", "cooking_time", "view_count"]
    list_filter = ["cuisine"]
    search_fields = ["title"]
    inlines = [RecipeIngredientInline]  # 레시피 화면 안에서 재료도 같이 보기


@admin.register(RecipeFavorite, RecipeView)
class RecipeFavoriteAdmin(admin.ModelAdmin):
    list_display = ["user", "recipe"]
    raw_id_fields = ["recipe"]  # 레시피 1,600여 개를 선택 목록으로 펼치지 않고 번호로 고른다


@admin.register(RecipeReaction)
class RecipeReactionAdmin(RecipeFavoriteAdmin):
    list_display = ["user", "recipe", "value"]
