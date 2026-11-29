from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response


@api_view(["GET"])
@permission_classes([AllowAny])
def health(request):
    """프론트에서 백엔드 연결을 확인하는 용도"""
    return Response({"status": "ok"})
