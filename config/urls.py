from django.contrib import admin
from django.urls import include, path
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from fridge.views import SignupView, health, signup_check

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/health/', health),
    path('api/signup/', SignupView.as_view()),
    path('api/signup/check/', signup_check),  # 아이디 중복확인
    # 로그인: username·password 를 보내면 access·refresh 토큰을 돌려준다
    path('api/token/', TokenObtainPairView.as_view()),
    path('api/token/refresh/', TokenRefreshView.as_view()),
    path('api/', include('fridge.urls')),
]
