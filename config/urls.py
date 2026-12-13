import os

from django.contrib import admin
from django.urls import include, path
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from fridge.views import LoginThrottle, SignupThrottle, SignupView, health, signup_check

urlpatterns = [
    # 배포에서는 DJANGO_ADMIN_URL 로 관리자 주소를 숨긴다. 그러면 /admin/ 은 404
    # 앞뒤 / 는 있든 없든 맞춰 준다 ('/abc', 'abc', 'abc/' 모두 abc/). 비어 있으면 admin/
    path((os.environ.get('DJANGO_ADMIN_URL', '').strip().strip('/') or 'admin') + '/', admin.site.urls),
    path('api/health/', health),
    path('api/signup/', SignupView.as_view(throttle_classes=[SignupThrottle])),
    path('api/signup/check/', signup_check),  # 아이디 중복확인
    # 로그인: username·password 를 보내면 access·refresh 토큰을 돌려준다
    path('api/token/', TokenObtainPairView.as_view(throttle_classes=[LoginThrottle])),
    path('api/token/refresh/', TokenRefreshView.as_view()),
    path('api/', include('fridge.urls')),
]
