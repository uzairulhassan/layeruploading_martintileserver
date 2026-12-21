from django.urls import path
from rest_framework.routers import DefaultRouter

from .public_views import share_display, share_document
from .views import ShareLinkViewSet

router = DefaultRouter()
router.register("", ShareLinkViewSet, basename="share_link")

app_name = "shares_api"
urlpatterns = router.urls

# Mounted at /s/ in config/urls.py. Tiles under /s/<token>/<layer_id>/... are served by Nginx.
public_urlpatterns = [
    path("<str:token>", share_document, name="share_document"),
    path("<str:token>/display", share_display, name="share_display"),
]
