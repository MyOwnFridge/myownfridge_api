from rest_framework import generics, viewsets
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .models import Ingredient, Recipe, ShoppingItem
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
    """GET·POST /api/ingredients/, PATCH·DELETE /api/ingredients/<id>/"""

    queryset = Ingredient.objects.all()  # 정렬은 모델에 정한 유통기한 가까운 순
    serializer_class = IngredientSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]


class ShoppingItemViewSet(MyDataViewSet):
    """GET·POST /api/shopping-items/, PATCH /api/shopping-items/<id>/ (체크/해제)"""

    queryset = ShoppingItem.objects.all()  # 정렬은 모델에 정한 안 산 것 먼저
    serializer_class = ShoppingItemSerializer
    http_method_names = ["get", "post", "patch", "head", "options"]


class RecipeViewSet(viewsets.ReadOnlyModelViewSet):
    """GET /api/recipes/ (목록), GET /api/recipes/<id>/ (상세). 레시피는 모두가 같이 보므로 사용자로 거르지 않는다"""

    queryset = Recipe.objects.prefetch_related("ingredients")  # 재료를 레시피마다 따로 읽지 않고 한 번에 읽는다

    def get_serializer_class(self):
        return RecipeListSerializer if self.action == "list" else RecipeDetailSerializer
