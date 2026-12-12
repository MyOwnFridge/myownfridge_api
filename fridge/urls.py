from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

# 라우터: 뷰셋 하나로 목록 주소(/ingredients/)와 하나짜리 주소(/ingredients/<id>/)를 만들어 준다
router = SimpleRouter()
router.register("ingredients", views.IngredientViewSet)
router.register("shopping-items", views.ShoppingItemViewSet)
router.register("recipes", views.RecipeViewSet)

urlpatterns = router.urls + [
    path("me/", views.MeView.as_view()),
    path("me/password/", views.change_password),
    path("favorites/", views.FavoriteListView.as_view()),
    path("recent-recipes/", views.RecentRecipeListView.as_view()),
    path("cooked-recipes/", views.CookedRecipeListView.as_view()),
    path("recommendations/", views.RecommendationListView.as_view()),
    path("missing-ingredients/", views.missing_ingredients),
    path("survey/", views.SurveyView.as_view()),
]
