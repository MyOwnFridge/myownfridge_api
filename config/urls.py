import os

from django.contrib import admin
from django.urls import include, path
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from fridge.views import LoginThrottle, SignupView, health, signup_check

urlpatterns = [
    # 배포에서는 DJANGO_ADMIN_URL 로 관리자 주소를 숨긴다. 그러면 /admin/ 은 404
    path(os.environ.get('DJANGO_ADMIN_URL', 'admin/'), admin.site.urls),
    path('api/health/', health),
    path('api/signup/', SignupView.as_view(throttle_classes=[LoginThrottle])),
    path('api/signup/check/', signup_check),  # 아이디 중복확인
    # 로그인: username·password 를 보내면 access·refresh 토큰을 돌려준다
    path('api/token/', TokenObtainPairView.as_view(throttle_classes=[LoginThrottle])),
    path('api/token/refresh/', TokenRefreshView.as_view()),
    path('api/', include('fridge.urls')),
]
