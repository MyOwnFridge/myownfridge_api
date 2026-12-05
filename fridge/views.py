from django.db.models import F
from rest_framework import generics, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .models import Ingredient, Recipe, RecipeFavorite, RecipeView, ShoppingItem
from .serializers import (
    IngredientSerializer, RecipeDetailSerializer, RecipeListSerializer, ShoppingItemSerializer,
    SignupSerializer,
)


@api_view(["GET"])
@permission_classes([AllowAny])
def health(request):
    """프론트에서 백엔드 연결을 확인하는 용도"""
    return Response({"status": "ok"})


class SignupView(generics.CreateAPIView):
    """POST /api/signup/ 회원가입. 아직 계정이 없으니 로그인 없이 연다"""

    serializer_class = SignupSerializer
    permission_classes = [AllowAny]
    authentication_classes = []  # 오래된 토큰이 헤더에 남아 있어도 가입은 되게 토큰을 읽지 않는다


class MyDataViewSet(viewsets.ModelViewSet):
    """조회·등록·수정·삭제를 만들어 주되, 로그인한 사용자 본인의 데이터만 다룬다"""

    def get_queryset(self):
        return super().get_queryset().filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)  # 주인은 요청에 담긴 값이 아니라 로그인한 사용자


class IngredientViewSet(MyDataViewSet):
    """GET·POST /api/ingredients/, PATCH·DELETE /api/ingredients/<id>/. ?category=채소 로 종류별 조회"""

    queryset = Ingredient.objects.all()  # 정렬은 모델에 정한 유통기한 가까운 순
    serializer_class = IngredientSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        queryset = super().get_queryset()
        category = self.request.query_params.get("category")
        return queryset.filter(category=category) if category else queryset


class ShoppingItemViewSet(MyDataViewSet):
    """GET·POST /api/shopping-items/, PATCH /api/shopping-items/<id>/ (체크/해제)"""

    queryset = ShoppingItem.objects.all()  # 정렬은 모델에 정한 안 산 것 먼저
    serializer_class = ShoppingItemSerializer
    http_method_names = ["get", "post", "patch", "head", "options"]


class RecipeViewSet(viewsets.ReadOnlyModelViewSet):
    """GET /api/recipes/ (목록), GET /api/recipes/<id>/ (상세). 레시피는 모두가 같이 보므로 사용자로 거르지 않는다
    ?cuisine=한식 으로 한식·양식·일식·기타만 볼 수 있다"""

    queryset = Recipe.objects.prefetch_related("ingredients")  # 재료를 레시피마다 따로 읽지 않고 한 번에 읽는다

    def get_queryset(self):
        cuisine = self.request.query_params.get("cuisine")
        return self.queryset.filter(cuisine=cuisine) if cuisine else self.queryset

    def get_serializer_class(self):
        return RecipeListSerializer if self.action == "list" else RecipeDetailSerializer

    @action(detail=True, methods=["post", "delete"])
    def favorite(self, request, pk=None):
        """POST /api/recipes/<id>/favorite/ 찜, DELETE 같은 주소로 찜 해제"""
        recipe = self.get_object()  # 없는 레시피면 404
        if request.method == "POST":
            # 이미 찜한 레시피를 또 눌러도 오류 없이 하나만 남긴다
            RecipeFavorite.objects.get_or_create(user=request.user, recipe=recipe)
            return Response({"favorited": True}, status=201)
        RecipeFavorite.objects.filter(user=request.user, recipe=recipe).delete()
        return Response(status=204)

    @action(detail=True, methods=["post"])
    def view(self, request, pk=None):
        """POST /api/recipes/<id>/view/ 상세 화면을 열 때 한 번 부른다. 조회수 +1, 최근 본 기록 저장"""
        recipe = self.get_object()  # 없는 레시피면 404
        # 동시에 여러 명이 열어도 숫자가 빠지지 않게 DB에서 바로 1을 더한다
        Recipe.objects.filter(pk=recipe.pk).update(view_count=F("view_count") + 1)
        RecipeView.objects.update_or_create(user=request.user, recipe=recipe)  # 다시 보면 시간만 갱신
        recipe.refresh_from_db(fields=["view_count"])
        return Response({"view_count": recipe.view_count})


class FavoriteListView(generics.ListAPIView):
    """GET /api/favorites/ 내가 찜한 레시피 목록. 레시피 목록과 같은 모양, 최근 찜한 순"""

    serializer_class = RecipeListSerializer

    def get_queryset(self):
        return (
            Recipe.objects.filter(favorites__user=self.request.user)
            .order_by("-favorites__created_at", "-favorites__id")
            .prefetch_related("ingredients")
        )


class RecentRecipeListView(generics.ListAPIView):
    """GET /api/recent-recipes/ 내가 최근 본 레시피 20개. 레시피 목록과 같은 모양, 최근 본 순"""

    serializer_class = RecipeListSerializer

    def get_queryset(self):
        return (
            Recipe.objects.filter(views__user=self.request.user)
            .order_by("-views__viewed_at", "-views__id")
            .prefetch_related("ingredients")[:20]
        )
