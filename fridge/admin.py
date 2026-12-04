from django.contrib import admin

from .models import Ingredient, Recipe, RecipeIngredient, ShoppingItem

admin.site.register([Ingredient, ShoppingItem])


class RecipeIngredientInline(admin.TabularInline):
    model = RecipeIngredient
    extra = 0


@admin.register(Recipe)
class RecipeAdmin(admin.ModelAdmin):
    list_display = ["title", "category", "cooking_time"]
    search_fields = ["title"]
    inlines = [RecipeIngredientInline]  # 레시피 화면 안에서 재료도 같이 보기
