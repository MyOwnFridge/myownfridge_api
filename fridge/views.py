from django.db.models import BooleanField, Count, Exists, F, IntegerField, Max, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from rest_framework import generics, viewsets
from rest_framework.decorators import action, api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle

from .models import (
    Ingredient, Profile, Recipe, RecipeCooked, RecipeFavorite, RecipeIngredient, RecipeReaction, RecipeView,
    ShoppingItem, Survey, expiring_soon, fresh_ingredients,
)
from .recipe_parser import normalize
from .serializers import (
    IngredientSerializer, ProfileSerializer, ReactionSerializer, RecipeDetailSerializer, RecipeListSerializer,
    PasswordChangeSerializer, RecommendationSerializer, ShoppingItemSerializer, SignupSerializer, SurveySerializer,
)


class PagePagination(PageNumberPagination):
    """?page=2&page_size=4 로 쪽을 나눈다. 응답은 {"count", "next", "previous", "results"}.
    없는 쪽은 404. 레시피·찜·최근 본·추천 목록이 같이 쓴다"""

    page_size = 12
    page_size_query_param = "page_size"
    max_page_size = 50


def with_reactions(recipes, user):
    """레시피 카드에 필요한 점수(like_score), 좋아요 수(like_count), 내 반응(my_reaction),
    내가 찜했는지(is_favorite)를 붙인다. 레시피를 하나씩 세지 않고 레시피를 읽는 쿼리 하나 안에서 같이 계산한다"""
    reactions = RecipeReaction.objects.filter(recipe=OuterRef("pk"))
    score = reactions.values("recipe").annotate(total=Sum("value")).values("total")
    likes = reactions.filter(value=1).values("recipe").annotate(total=Count("id")).values("total")
    if user.is_authenticated:
        my_reaction = Subquery(reactions.filter(user=user).values("value")[:1])
        is_favorite = Exists(RecipeFavorite.objects.filter(recipe=OuterRef("pk"), user=user))
    else:  # 로그인하지 않고 레시피를 읽을 때: 내 반응·찜은 없다
        my_reaction = Value(None, output_field=IntegerField())
        is_favorite = Value(False, output_field=BooleanField())
    return recipes.annotate(
        like_score=Coalesce(Subquery(score), 0),
        like_count=Coalesce(Subquery(likes), 0),
        my_reaction=my_reaction,
        is_favorite=is_favorite,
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


class ClientIPMixin:
    """횟수를 셀 때 쓰는 손님 IP. Render 앞의 Cloudflare 가 넣어 주는 CF-Connecting-IP 를 쓴다.
    X-Forwarded-For 는 손님이 마음대로 적어 보낼 수 있어서(Render 는 뒤에 덧붙이기만 한다) 믿지 않는다.
    손님이 CF-Connecting-IP 를 직접 보내면 Cloudflare 가 403 으로 막는다. 내 컴퓨터(Cloudflare 없음)는 REMOTE_ADDR"""

    def get_ident(self, request):
        # shortcut: Cloudflare 를 거치지 않고 서버에 바로 붙으면 이 헤더도 위조된다. 직접 도메인·다른 호스팅으로 옮기면 다시 본다
        return request.headers.get("CF-Connecting-IP") or request.META.get("REMOTE_ADDR")


class AnonThrottle(ClientIPMixin, AnonRateThrottle):
    """로그인 없이 쓰는 API: 같은 IP 1분에 30번까지"""


class LoginThrottle(ClientIPMixin, AnonRateThrottle):
    """로그인: 같은 IP + 같은 아이디는 1분에 10번까지 (넘으면 429). 한 계정의 비밀번호를 마구 넣어 보지 못하게 한다.
    아이디까지 같이 세서, 학교 와이파이처럼 IP를 같이 쓰는 다른 사람은 막히지 않는다"""

    scope = "login"

    def get_cache_key(self, request, view):
        username = str(request.data.get("username", "")).strip().lower()[:150]
        return self.cache_format % {"scope": self.scope, "ident": f"{self.get_ident(request)}:{username}"}


class SignupThrottle(ClientIPMixin, AnonRateThrottle):
    """회원가입: 같은 IP 1분에 20번까지. 계정을 마구 만들지 못하게 한다 (로그인과 따로 센다)"""

    scope = "signup"


@api_view(["GET"])
@permission_classes([AllowAny])
@authentication_classes([])  # 가입 전이라 토큰을 읽지 않는다
@throttle_classes([AnonThrottle])  # 아이디를 마구 찔러 보지 못하게 같은 IP는 1분에 30번까지 (넘으면 429)
def signup_check(request):
    """GET /api/signup/check/?username=kim 아이디 중복확인.
    쓸 수 있으면 200 {"available": true}, 이미 있거나 쓸 수 없는 아이디면 400 {"username": ["안내 문장"]}
    가입(SignupSerializer)과 같은 검사를 쓰므로 여기서 통과하면 가입에서도 아이디로는 거절되지 않는다"""
    serializer = SignupSerializer(data={"username": request.query_params.get("username", "")})
    serializer.is_valid()  # 비밀번호가 없다는 오류는 무시하고 아이디 오류만 본다
    if "username" in serializer.errors:
        return Response({"username": serializer.errors["username"]}, status=400)
    return Response({"available": True})


class PasswordCheckThrottle(ClientIPMixin, UserRateThrottle):
    """비밀번호를 확인하는 API(비밀번호 변경·회원탈퇴)는 합쳐서 같은 사용자 1분에 5번까지 (넘으면 429).
    로그인된 토큰만 가진 사람이 지금 비밀번호를 마구 찔러 보지 못하게 한다"""

    scope = "password"


@api_view(["POST"])
@throttle_classes([PasswordCheckThrottle])
def change_password(request):
    """POST /api/me/password/ {"old_password", "new_password"} 비밀번호 변경. 성공 204,
    지금 비밀번호가 틀리거나 새 비밀번호가 규칙에 안 맞으면 400 (어느 칸이 틀렸는지 칸 이름으로 알려 준다)"""
    serializer = PasswordChangeSerializer(data=request.data, context={"request": request})
    serializer.is_valid(raise_exception=True)
    request.user.set_password(serializer.validated_data["new_password"])  # 해시로 바꿔 저장
    request.user.save(update_fields=["password"])
    # shortcut: 이미 받은 토큰(다른 기기·탭 로그인)은 만료될 때까지(access 1시간, refresh 7일) 계속 쓸 수 있다.
    # 바꾼 순간 다른 로그인을 끊으려면 SimpleJWT 토큰 블랙리스트(token_blacklist 앱 + 마이그레이션)를 켠다
    return Response(status=204)


class MeView(generics.RetrieveUpdateDestroyAPIView):
    """GET /api/me/ 내 정보·통계, PATCH 닉네임·소개 수정, DELETE 회원탈퇴 {"password": "..."}
    로그아웃은 프론트가 토큰을 지우면 되므로 API 가 없다"""

    serializer_class = ProfileSerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]

    def get_object(self):
        user = self.request.user
        return Profile.objects.get_or_create(user=user, defaults={"nickname": user.username[:20]})[0]  # 닉네임은 20자까지

    def get_throttles(self):
        # 회원탈퇴만 비밀번호를 확인하므로 DELETE 에만 횟수 제한을 건다 (내 정보 보기·수정은 제한 없음)
        return [PasswordCheckThrottle()] if self.request.method == "DELETE" else super().get_throttles()

    def destroy(self, request, *args, **kwargs):
        # 토큰을 잠깐 빼앗긴 경우에도 계정이 지워지지 않게 비밀번호를 한 번 더 확인한다
        if not request.user.check_password(request.data.get("password") or ""):
            return Response({"password": ["비밀번호가 맞지 않습니다."]}, status=400)
        request.user.delete()  # 재료·장보기·찜·반응·최근 본 기록·프로필도 같이 지워진다
        return Response(status=204)


class SurveyView(generics.RetrieveUpdateAPIView):
    """GET /api/survey/ 내 설문 답과 추천 난이도 (아직 안 했으면 404)
    PUT /api/survey/ {"experience": 0~3, "knife": 0~3, "time": 0~3} 처음 답하기·다시 답하기
    보기 글자는 OPTIONS /api/survey/ 의 choices 로 볼 수 있다"""

    serializer_class = SurveySerializer
    http_method_names = ["get", "put", "head", "options"]

    def get_object(self):
        if self.request.method in ["GET", "HEAD"]:
            return get_object_or_404(Survey, user=self.request.user)
        # OPTIONS 는 PUT 보기 목록을 만들 때 이걸 부르는데, 404 면 보기 목록을 통째로 빼 버린다.
        # 그래서 설문 전에는 저장하지 않은 빈 설문을 돌려준다
        return Survey.objects.filter(user=self.request.user).first() or Survey(user=self.request.user)

    def update(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # 처음이면 새로 만들고, 이미 답했으면 바꾼다. 첫 답을 거의 동시에 두 번 보내도
        # 찾기와 만들기를 DB 가 한 번에 처리해서 설문이 1개만 남는다 (따로 하면 하나가 중복 오류로 500)
        survey, _ = Survey.objects.update_or_create(user=request.user, defaults=serializer.validated_data)
        return Response(self.get_serializer(survey).data)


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


def missing_rows(recipes_by_name, have):
    """{재료 이름: [레시피]} 중 가진 재료(have, 정리된 이름 집합)에 없는 것만 [{"name", "recipes"}]로. 여러 레시피에 쓰이는 재료 먼저"""
    missing = [{"name": name, "recipes": recipes} for name, recipes in recipes_by_name.items() if name not in have]
    missing.sort(key=lambda row: (-len(row["recipes"]), row["name"]))
    return missing


def favorite_recipes_by_ingredient(user):
    """내가 찜한 레시피의 재료 이름 -> 그 재료를 쓰는 레시피 [{"id", "title"}] (최근 찜한 순). 쿼리 1번"""
    rows = (RecipeIngredient.objects.filter(recipe__favorites__user=user)
            .order_by("-recipe__favorites__created_at", "recipe_id")
            .values_list("name", "recipe_id", "recipe__title"))
    recipes = {}
    for name, recipe_id, title in rows:
        recipes.setdefault(name, []).append({"id": recipe_id, "title": title})
    return recipes


class ShoppingItemViewSet(MyDataViewSet):
    """GET·POST /api/shopping-items/, PATCH /api/shopping-items/<id>/ (체크/해제)
    항목마다 그 재료를 쓰는 내 찜 레시피(recipes, 최대 3개)를 같이 준다"""

    queryset = ShoppingItem.objects.all()  # 정렬은 모델에 정한 안 산 것 먼저
    serializer_class = ShoppingItemSerializer
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "recipes": favorite_recipes_by_ingredient(self.request.user)}

    @action(detail=False)
    def suggestions(self, request):
        """GET /api/shopping-items/suggestions/ : 찜한 레시피 재료 중 냉장고에 없는 것. 여러 레시피에 쓰이는 재료 먼저
        유통기한이 지난 재료는 냉장고에 없는 것으로 보고 부족한 재료에 넣는다"""
        fresh = fresh_ingredients(Ingredient.objects.filter(user=request.user))
        fridge = {normalize(name) for name in fresh.values_list("name", flat=True)}
        return Response(missing_rows(favorite_recipes_by_ingredient(request.user), fridge))


@api_view(["GET"])
@permission_classes([AllowAny])
@authentication_classes([])  # 로그인하지 않고 쓰는 화면이라 토큰을 읽지 않는다
def missing_ingredients(request):
    """GET /api/missing-ingredients/?recipes=1,2,3&have=계란,양파 로그인하지 않았을 때의 "부족한 재료".
    recipes = 찜한 레시피 번호(브라우저에 저장된 것, 최대 60개), have = 내 냉장고에 있는 재료 이름(브라우저에 저장된 것)
    로그인했을 때의 /api/shopping-items/suggestions/ 와 같은 모양으로 답한다. 아무것도 저장하지 않는다"""
    # isdigit 은 "²" 도 숫자로 봐서 int() 가 500 을 낸다. isdecimal 은 int() 로 바꿀 수 있는 글자만 통과시킨다
    ids = [int(n) for n in request.query_params.get("recipes", "").split(",") if n.strip().isdecimal()][:60]
    rows = (RecipeIngredient.objects.filter(recipe_id__in=ids).order_by("recipe_id")
            .values_list("name", "recipe_id", "recipe__title"))
    recipes = {}
    for name, recipe_id, title in rows:
        recipes.setdefault(name, []).append({"id": recipe_id, "title": title})
    return Response(missing_rows(recipes, names_from_query(request.query_params.get("have", ""))))


class RecipeViewSet(viewsets.ReadOnlyModelViewSet):
    """GET /api/recipes/ (목록), GET /api/recipes/<id>/ (상세). 레시피는 모두가 같이 보므로 사용자로 거르지 않는다
    ?cuisine=한식 으로 한식·양식·일식·기타만, ?ordering=-like_score 로 인기순(점수 같으면 최신 id 순)"""

    queryset = Recipe.objects.prefetch_related("ingredients")  # 재료를 레시피마다 따로 읽지 않고 한 번에 읽는다
    pagination_class = PagePagination

    def get_queryset(self):
        recipes = with_reactions(self.queryset, self.request.user)
        cuisine = self.request.query_params.get("cuisine")
        if cuisine:
            recipes = recipes.filter(cuisine=cuisine)
        if self.request.query_params.get("ordering") == "-like_score":
            recipes = recipes.order_by("-like_score", "-id")
        return recipes

    def get_permissions(self):
        # 레시피 목록·상세는 로그인하지 않아도 읽을 수 있다. 찜·좋아요·조회 기록·만들었어요는 로그인해야 한다
        if self.action in ("list", "retrieve"):
            return [AllowAny()]
        return super().get_permissions()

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

    @action(detail=True, methods=["post"])
    def cooked(self, request, pk=None):
        """POST /api/recipes/<id>/cooked/ "만들었어요". 누를 때마다 기록 1개.
        이 레시피 재료 중 내 냉장고에 있는 "임박" 재료(유통기한이 오늘~3일 뒤) 수를 아낀 재료로 같이 남긴다
        (유통기한이 없거나 이미 지났거나 3일보다 많이 남은 재료는 아낀 것으로 세지 않는다)"""
        recipe = self.get_object()  # 없는 레시피면 404
        soon = expiring_soon(Ingredient.objects.filter(user=request.user))
        have = {normalize(name) for name in soon.values_list("name", flat=True)}
        saved = len(have & set(recipe.ingredients.values_list("name", flat=True)))
        RecipeCooked.objects.create(user=request.user, recipe=recipe, saved_ingredients=saved)
        cooked_count = RecipeCooked.objects.filter(user=request.user).count()
        return Response({"saved_ingredients": saved, "cooked_count": cooked_count}, status=201)

    @action(detail=True, methods=["put", "delete"])
    def reaction(self, request, pk=None):
        """PUT /api/recipes/<id>/reaction/ {"value": 1 또는 -1} 좋아요·싫어요 저장·변경, DELETE 로 취소"""
        recipe = self.get_object()  # 없는 레시피면 404
        if request.method == "DELETE":
            RecipeReaction.objects.filter(user=request.user, recipe=recipe).delete()
            return Response(status=204)
        serializer = ReactionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        value = serializer.validated_data["value"]
        # 이미 반응이 있으면 값만 바꾼다. 좋아요 -> 싫어요면 점수가 +1 에서 -1 로
        RecipeReaction.objects.update_or_create(user=request.user, recipe=recipe, defaults={"value": value})
        like_score = RecipeReaction.objects.filter(recipe=recipe).aggregate(total=Sum("value"))["total"]
        return Response({"value": value, "like_score": like_score})


class FavoriteListView(generics.ListAPIView):
    """GET /api/favorites/ 내가 찜한 레시피 목록. 레시피 목록과 같은 모양, 최근 찜한 순"""

    serializer_class = RecipeListSerializer
    pagination_class = PagePagination

    def get_queryset(self):
        return with_reactions(
            Recipe.objects.filter(favorites__user=self.request.user)
            .order_by("-favorites__created_at", "-favorites__id")
            .prefetch_related("ingredients"),
            self.request.user,
        )


class RecentRecipeListView(generics.ListAPIView):
    """GET /api/recent-recipes/ 내가 최근 본 레시피 20개. 레시피 목록과 같은 모양, 최근 본 순"""

    serializer_class = RecipeListSerializer
    pagination_class = PagePagination  # 20개 안에서 쪽을 나눈다

    def get_queryset(self):
        return with_reactions(
            Recipe.objects.filter(views__user=self.request.user)
            .order_by("-views__viewed_at", "-views__id")
            .prefetch_related("ingredients"),
            self.request.user,
        )[:20]


class CookedRecipeListView(generics.ListAPIView):
    """GET /api/cooked-recipes/ 내가 "만들었어요"를 누른 레시피. 같은 레시피는 한 번만, 마지막으로 만든 순"""

    serializer_class = RecipeListSerializer
    pagination_class = PagePagination

    def get_queryset(self):
        return with_reactions(
            Recipe.objects.filter(cooked__user=self.request.user)
            .annotate(last_cooked=Max("cooked__cooked_at"))
            .order_by("-last_cooked", "-id")
            .prefetch_related("ingredients"),
            self.request.user,
        )


def names_from_query(value):
    """'계란, 양파' -> {'달걀', '양파'}. 레시피 재료와 같은 규칙으로 이름을 정리해야 서로 맞는다"""
    return {normalize(name) for name in value.split(",") if name.strip()}


class RecommendationListView(generics.ListAPIView):
    """GET /api/recommendations/ 가진 재료와 많이 겹치는 레시피 순
    (같으면 좋아요 점수 순, 그것도 같으면 부족한 재료가 적은 순, 마지막은 id 순)
    ?ingredients=계란,양파 : 입력한 재료로 찾기. 안 보내면 내 냉장고 재료
    ?expiring=1 : 내 냉장고에서 임박 재료만 써서 찾기
    ?exclude=피망,브로콜리 : 이 재료가 들어간 레시피는 뺀다
    설문(/api/survey/)을 했으면 내 추천 난이도 이하 레시피만 (쉬움이면 쉬움만, 보통이면 쉬움·보통)"""

    serializer_class = RecommendationSerializer
    pagination_class = PagePagination

    def have(self):
        params = self.request.query_params
        if params.get("ingredients"):
            return names_from_query(params["ingredients"])
        fridge = fresh_ingredients(Ingredient.objects.filter(user=self.request.user))  # 지난 재료는 없는 것으로 본다
        if params.get("expiring") == "1":
            fridge = expiring_soon(fridge)
        return {normalize(name) for name in fridge.values_list("name", flat=True)}

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "have": self.have()}

    def get_queryset(self):
        have = self.have()
        recipes = with_reactions(Recipe.objects.prefetch_related("ingredients"), self.request.user)
        exclude = names_from_query(self.request.query_params.get("exclude", ""))
        if exclude:
            recipes = recipes.exclude(ingredients__name__in=exclude)
        survey = Survey.objects.filter(user=self.request.user).first()
        if survey:
            recipes = recipes.filter(level__in=Survey.LEVELS[:Survey.LEVELS.index(survey.level) + 1])
        # 재료가 하나도 없으면 아무것도 겹치지 않으므로 빈 목록
        return (
            recipes.annotate(
                match_count=Count("ingredients", filter=Q(ingredients__name__in=have), distinct=True),
                ingredient_count=Count("ingredients", distinct=True),
            )
            .filter(match_count__gt=0)
            # 재료 수가 적을수록 부족한 재료(= 재료 수 - 겹침 수)도 적다
            .order_by("-match_count", "-like_score", "ingredient_count", "id")
        )
