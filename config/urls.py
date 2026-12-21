from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

from apps.layers.tile_auth import validate_tile_request
from apps.layers.urls import group_urlpatterns
from apps.shares.urls import public_urlpatterns as share_urlpatterns

urlpatterns = [
    path("admin/", admin.site.urls),
    # Share links: document + display switches. Tiles under /s/ are served by Nginx + Martin.
    path("s/", include(share_urlpatterns)),
    # Nginx auth_request target (blocked publicly by Nginx; see ../geo_infra).
    path("tiles-auth/validate/", validate_tile_request, name="tile_auth_validate"),
    path("api/auth/", include("apps.accounts.urls")),
    path("api/layers/", include("apps.layers.urls")),
    path("api/layer-groups/", include((group_urlpatterns, "layer_groups_api"))),
    path("api/maps/", include("apps.maps.urls")),
    path("api/share-links/", include("apps.shares.urls")),
    path("", include("apps.core.urls")),
]

# Branded browser error pages (HTML). /api/ unmatched routes still get JSON.
handler404 = "apps.core.error_views.page_not_found"
handler403 = "apps.core.error_views.permission_denied"
handler500 = "apps.core.error_views.server_error"

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
else:
    # Serve uploaded media in production when no separate reverse-proxy is used.
    urlpatterns += [
        re_path(r"^media/(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT}),
    ]
