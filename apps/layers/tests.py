import json
from io import StringIO
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import RequestFactory, TestCase, override_settings
from rest_framework.test import APIClient

from apps.accounts.roles import ensure_user_role
from apps.shares.models import ShareLink
from apps.shares.policy import check_link_status

from .models import LayerInfo, LayerShare
from .tile_auth import authorize_tile_request, validate_tile_request

SECRET = "test-geolayers-secret"
TABLE = "layer_" + "a" * 32


@override_settings(TILE_AUTH_SHARED_SECRET=SECRET, MARTIN_LAYER_FUNCTION="geolayers_tile")
class TileAuthTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.owner = users.create_user("owner", "owner@example.com", "pw-12345!")
        self.viewer = users.create_user("viewer", "viewer@example.com", "pw-12345!")
        self.stranger = users.create_user("stranger", "stranger@example.com", "pw-12345!")
        self.layer = LayerInfo.objects.create(
            owner=self.owner, name="Roads", schema_name="layers_data", table_name=TABLE
        )
        LayerShare.objects.create(layer=self.layer, shared_with=self.viewer, shared_by=self.owner)
        self.factory = RequestFactory()

    def _request(self, user=None, **headers):
        request = self.factory.get("/tiles-auth/validate/", **headers)
        from django.contrib.auth.models import AnonymousUser

        request.user = user or AnonymousUser()
        return request

    def _decide(self, uri, user=None, **headers):
        return authorize_tile_request(self._request(user, **headers), uri)

    def _share_uri(self, link):
        return f"/s/{link.token}/{self.layer.id}/1/1/1.pbf"

    # ------------------------------------------------------------ map builder tiles
    def test_owner_and_shared_user_allowed_with_validated_table(self):
        for user in (self.owner, self.viewer):
            decision = self._decide(f"/tiles/geolayers_tile/3/4/5?layer={TABLE}", user)
            self.assertEqual(decision.status, 204)
            self.assertEqual(decision.layer_table, TABLE)

    def test_anonymous_needs_sign_in(self):
        self.assertEqual(self._decide(f"/tiles/geolayers_tile/3/4/5?layer={TABLE}").status, 401)

    def test_unshared_user_is_refused(self):
        self.assertEqual(self._decide(f"/tiles/geolayers_tile/3/4/5?layer={TABLE}", self.stranger).status, 403)

    def test_unknown_or_malformed_layer_is_refused(self):
        self.assertEqual(
            self._decide("/tiles/geolayers_tile/3/4/5?layer=layer_" + "b" * 32, self.owner).status, 403
        )
        self.assertEqual(self._decide("/tiles/geolayers_tile/3/4/5?layer=pg_shadow", self.owner).status, 403)
        self.assertEqual(self._decide("/tiles/riyadh_roads/3/4/5", self.owner).status, 403)

    def test_bearer_jwt_is_accepted(self):
        from rest_framework_simplejwt.tokens import AccessToken

        token = AccessToken.for_user(self.viewer)
        decision = self._decide(
            f"/tiles/geolayers_tile/3/4/5?layer={TABLE}", HTTP_AUTHORIZATION=f"Bearer {token}"
        )
        self.assertEqual(decision.status, 204)

    # ------------------------------------------------------------ view
    def test_view_requires_shared_secret_and_sets_headers(self):
        link = ShareLink.objects.create(layer=self.layer, created_by=self.owner)
        bad = validate_tile_request(
            self._request(HTTP_X_ORIGINAL_URI=self._share_uri(link), HTTP_X_TILE_AUTH_SECRET="nope")
        )
        self.assertEqual(bad.status_code, 403)

        ok = validate_tile_request(
            self._request(HTTP_X_ORIGINAL_URI=self._share_uri(link), HTTP_X_TILE_AUTH_SECRET=SECRET)
        )
        self.assertEqual(ok.status_code, 204)
        self.assertEqual(ok["X-Tile-Layer"], TABLE)

        denied = validate_tile_request(
            self._request(HTTP_X_ORIGINAL_URI=f"/s/missing/{self.layer.id}/1/1/1.pbf", HTTP_X_TILE_AUTH_SECRET=SECRET)
        )
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied["X-Tile-Deny-Reason"], "not_found")

    @override_settings(DEBUG=True)
    def test_debug_middleware_preserves_tile_denial(self):
        response = self.client.get(
            "/tiles-auth/validate/",
            HTTP_X_TILE_AUTH_SECRET=SECRET,
            HTTP_X_ORIGINAL_URI=f"/s/missing/{self.layer.id}/1/1/1.pbf",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response["X-Tile-Deny-Reason"], "not_found")
        self.assertEqual(response.content, b"")


# ---------------------------------------------------------------------------------------------
# API, serializer and fallback-proxy tests
# ---------------------------------------------------------------------------------------------
@override_settings(TILES_PUBLIC_URL="/tiles", MARTIN_LAYER_FUNCTION="geolayers_tile")
class LayerApiTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.owner = users.create_user("owner", "owner@example.com", "pw-12345!")
        self.viewer = users.create_user("viewer", "viewer@example.com", "pw-12345!")
        role = ensure_user_role()
        self.owner.roles.add(role)
        self.viewer.roles.add(role)
        self.layer = LayerInfo.objects.create(
            owner=self.owner, name="Roads", schema_name="layers_data", table_name=TABLE
        )
        LayerShare.objects.create(layer=self.layer, shared_with=self.viewer, shared_by=self.owner)
        self.api = APIClient()

    def test_layer_xyz_url_uses_function_source_and_is_absolute(self):
        self.api.force_authenticate(self.viewer)
        body = self.api.get(f"/api/layers/{self.layer.id}/").json()
        self.assertEqual(
            body["xyz_url"], f"http://testserver/tiles/geolayers_tile/{{z}}/{{x}}/{{y}}?layer={TABLE}"
        )
        self.assertEqual(body["source_layer"], TABLE)

    def test_preview_style_uses_draft_paint_not_saved_style(self):
        self.layer.geometry_type = LayerInfo.GeometryType.LINESTRING
        self.layer.style = {"color": "#ff0000", "strokeWidth": 2, "opacity": 0.9}
        self.layer.label_config = {"field": "name", "size": 14, "color": "#111111"}
        self.layer.save(update_fields=["geometry_type", "style", "label_config"])

        self.api.force_authenticate(self.owner)
        res = self.api.post(
            f"/api/layers/{self.layer.id}/preview-style/",
            {
                "style": {"color": "#00ff00", "strokeWidth": 4, "opacity": 0.5},
                "label_config": {},
            },
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertEqual(
            body["xyz_url"],
            f"http://testserver/tiles/geolayers_tile/{{z}}/{{x}}/{{y}}?layer={TABLE}",
        )
        self.assertEqual(body["source_id"], f"preview-src-{self.layer.id}")
        line = next(
            layer
            for layer in body["style_layers"]
            if layer["type"] == "line" and "label" not in layer["id"]
        )
        self.assertEqual(line["source-layer"], TABLE)
        self.assertEqual(line["paint"]["line-color"], "#00ff00")
        self.assertFalse(any(layer["type"] == "symbol" for layer in body["style_layers"]))
        self.assertNotIn("glyphs", body)
        self.assertNotIn("geometry_type", body)
        self.assertNotIn("source_layer", body)

    def test_sharing_again_updates_the_share(self):
        self.api.force_authenticate(self.owner)
        url = f"/api/layers/{self.layer.id}/share/"
        res = self.api.post(url, {"shared_with": self.viewer.id, "permission": "edit", "allow_public_maps": True}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        share = LayerShare.objects.get(layer=self.layer, shared_with=self.viewer)
        self.assertEqual((share.permission, share.allow_public_maps), ("edit", True))
        res = self.api.post(url, {"shared_with": self.viewer.id}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        share.refresh_from_db()
        self.assertEqual((share.permission, share.allow_public_maps), ("view", False))
        self.assertEqual(LayerShare.objects.filter(layer=self.layer).count(), 1)


class CategoricalStylePaintTests(TestCase):
    """colorBy / marker.iconBy become MapLibre match expressions for shares + builder."""

    def test_line_color_by_attribute(self):
        from apps.layers.share_style import build_layer_paint_layers

        owner = get_user_model().objects.create_user("cby", "cby@example.com", "pw-12345!")
        layer = LayerInfo.objects.create(
            owner=owner,
            name="Routes",
            schema_name="layers_data",
            table_name="layer_" + "c" * 32,
            geometry_type=LayerInfo.GeometryType.LINESTRING,
            style={
                "color": "#888888",
                "strokeWidth": 3,
                "opacity": 1,
                "colorBy": {
                    "field": "safety",
                    "default": "#888888",
                    "categories": {"danger": "#dc2626", "safe": "#16a34a"},
                },
            },
            attribute_schema=[{"name": "safety", "type": "text"}],
        )
        layers, _glyphs, icons = build_layer_paint_layers(layer=layer, source_id="s")
        self.assertEqual(icons, [])
        paint = layers[0]["paint"]["line-color"]
        self.assertEqual(paint[0], "match")
        self.assertEqual(paint[1], ["to-string", ["get", "safety"]])
        self.assertIn("danger", paint)
        self.assertIn("#dc2626", paint)
        self.assertEqual(paint[-1], "#888888")

    def test_point_icons_and_color_by(self):
        from apps.layers.share_style import build_layer_paint_layers

        owner = get_user_model().objects.create_user("ico", "ico@example.com", "pw-12345!")
        layer = LayerInfo.objects.create(
            owner=owner,
            name="Stations",
            schema_name="layers_data",
            table_name="layer_" + "d" * 32,
            geometry_type=LayerInfo.GeometryType.POINT,
            style={
                "color": "#0F2D53",
                "opacity": 0.9,
                "colorBy": {
                    "field": "station_type",
                    "default": "#0F2D53",
                    "categories": {"underground": "#2563eb", "surface": "#16a34a"},
                },
                "marker": {
                    "type": "icon",
                    "icon": "gl-station",
                    "iconBy": {
                        "field": "station_type",
                        "default": "gl-station",
                        "categories": {
                            "underground": "gl-underground",
                            "surface": "gl-station",
                        },
                    },
                },
            },
            attribute_schema=[{"name": "station_type", "type": "text"}],
        )
        layers, needs_glyphs, icons = build_layer_paint_layers(layer=layer, source_id="s")
        symbol = next(
            item
            for item in layers
            if item["type"] == "symbol" and "icon-image" in (item.get("layout") or {})
        )
        self.assertEqual(symbol["layout"]["icon-image"][0], "match")
        self.assertEqual(symbol["layout"]["icon-image"][1], ["to-string", ["get", "station_type"]])
        self.assertEqual(symbol["paint"]["icon-color"][0], "match")
        self.assertEqual(symbol["layout"]["icon-size"][0], "interpolate")
        self.assertTrue(symbol["layout"]["icon-allow-overlap"])
        self.assertTrue(symbol["layout"]["icon-ignore-placement"])
        self.assertFalse(needs_glyphs)  # icons alone do not need glyphs
        self.assertIn("gl-underground", icons)
        self.assertIn("gl-station", icons)

    def test_point_circles_and_lines_scale_with_zoom(self):
        from apps.layers.share_style import build_layer_paint_layers

        owner = get_user_model().objects.create_user("zoom", "zoom@example.com", "pw-12345!")
        points = LayerInfo.objects.create(
            owner=owner,
            name="Stops",
            schema_name="layers_data",
            table_name="layer_" + "f" * 32,
            geometry_type=LayerInfo.GeometryType.POINT,
            style={"color": "#0F2D53", "opacity": 0.8},
        )
        lines = LayerInfo.objects.create(
            owner=owner,
            name="Corridors",
            schema_name="layers_data",
            table_name="layer_" + "a" * 32,
            geometry_type=LayerInfo.GeometryType.LINESTRING,
            style={"color": "#2563EB", "strokeWidth": 4, "opacity": 1},
            label_config={"field": "name", "size": 12, "color": "#0F2D53"},
        )
        circle = build_layer_paint_layers(layer=points, source_id="s")[0][0]
        self.assertEqual(circle["paint"]["circle-radius"][0], "interpolate")
        line_layers, needs_glyphs, _icons = build_layer_paint_layers(layer=lines, source_id="s")
        line = next(item for item in line_layers if item["type"] == "line")
        label = next(item for item in line_layers if item["id"].endswith("-label"))
        self.assertEqual(line["paint"]["line-width"][0], "interpolate")
        self.assertTrue(needs_glyphs)
        self.assertEqual(label["minzoom"], 9)  # sparse default feature_count
        self.assertFalse(label["layout"]["text-allow-overlap"])
        self.assertEqual(label["layout"]["symbol-placement"], "line")
        self.assertEqual(label["layout"]["text-size"][0], "interpolate")

    def test_density_scales_point_icons_and_line_width(self):
        from apps.layers.share_style import build_layer_paint_layers, _density_profile

        owner = get_user_model().objects.create_user("dens", "dens@example.com", "pw-12345!")
        sparse = LayerInfo.objects.create(
            owner=owner,
            name="Sparse POIs",
            schema_name="layers_data",
            table_name="layer_" + "b" * 32,
            geometry_type=LayerInfo.GeometryType.POINT,
            feature_count=80,
            style={"color": "#0F2D53", "marker": {"type": "icon", "icon": "gl-station"}},
        )
        dense = LayerInfo.objects.create(
            owner=owner,
            name="Dense POIs",
            schema_name="layers_data",
            table_name="layer_" + "1" * 32,
            geometry_type=LayerInfo.GeometryType.POINT,
            feature_count=3010,
            style={"color": "#0F2D53", "marker": {"type": "icon", "icon": "gl-bus"}},
        )
        sparse_line = LayerInfo.objects.create(
            owner=owner,
            name="Sparse lines",
            schema_name="layers_data",
            table_name="layer_" + "2" * 32,
            geometry_type=LayerInfo.GeometryType.LINESTRING,
            feature_count=6,
            style={"color": "#00ADE5", "strokeWidth": 3, "opacity": 1},
        )
        medium_line = LayerInfo.objects.create(
            owner=owner,
            name="Medium lines",
            schema_name="layers_data",
            table_name="layer_" + "3" * 32,
            geometry_type=LayerInfo.GeometryType.LINESTRING,
            feature_count=117,
            style={"color": "#2563EB", "strokeWidth": 3, "opacity": 1},
        )
        self.assertEqual(_density_profile(80)["tier"], "sparse")
        self.assertEqual(_density_profile(3010)["tier"], "very_dense")
        sparse_layers = build_layer_paint_layers(layer=sparse, source_id="s")[0]
        dense_layers = build_layer_paint_layers(layer=dense, source_id="s")[0]
        sparse_icon = next(item for item in sparse_layers if item["id"].endswith("-symbol"))
        dense_icon = next(item for item in dense_layers if item["id"].endswith("-symbol"))
        # Busier layers stay as dots longer before switching to icons.
        self.assertLess(sparse_icon["minzoom"], dense_icon["minzoom"])
        sparse_w = build_layer_paint_layers(layer=sparse_line, source_id="s")[0][0]["paint"]["line-width"]
        medium_w = build_layer_paint_layers(layer=medium_line, source_id="s")[0][0]["paint"]["line-width"]
        self.assertGreater(sparse_w[4], medium_w[4])

    def test_icon_markers_are_dots_when_zoomed_out(self):
        from apps.layers.share_style import build_layer_paint_layers

        owner = get_user_model().objects.create_user("dots", "dots@example.com", "pw-12345!")
        layer = LayerInfo.objects.create(
            owner=owner,
            name="Stations",
            schema_name="layers_data",
            table_name="layer_" + "5" * 32,
            geometry_type=LayerInfo.GeometryType.POINT,
            feature_count=94,
            style={
                "color": "#0F2D53",
                "opacity": 0.8,
                "colorBy": {
                    "field": "line",
                    "default": "#0F2D53",
                    "categories": {"red": "#ff0000"},
                },
                "marker": {"type": "icon", "icon": "gl-metro"},
            },
            label_config={"field": "name"},
            attribute_schema=[{"name": "line", "type": "text"}, {"name": "name", "type": "text"}],
        )
        layers = build_layer_paint_layers(layer=layer, source_id="s")[0]
        dot, symbol, plain, label = layers
        self.assertEqual(plain["metadata"]["geolayers:role"], "marker-plain")
        self.assertEqual(plain["layout"]["visibility"], "none")
        self.assertEqual(dot["id"], f"{layer.table_name}-dot")
        self.assertEqual(dot["type"], "circle")
        self.assertEqual(symbol["id"], f"{layer.table_name}-symbol")
        # The dot draws until the icon zoom; the icon fades in over the zoom before it.
        icon_zoom = dot["maxzoom"]
        self.assertEqual(symbol["minzoom"], icon_zoom - 1)
        self.assertEqual(dot["paint"]["circle-opacity"][-2:], [icon_zoom, 0])
        self.assertEqual(symbol["paint"]["icon-opacity"][3:], [icon_zoom - 1, 0, icon_zoom, 0.8])
        # Dots keep the icon's categorical colour and stay small.
        self.assertEqual(dot["paint"]["circle-color"], symbol["paint"]["icon-color"])
        self.assertLessEqual(max(dot["paint"]["circle-radius"][4::2]), 4)
        # Dots stay unlabelled: names arrive with the icon, then move out as it grows.
        self.assertEqual(label["minzoom"], icon_zoom - 1)
        offset = label["layout"]["text-radial-offset"]
        self.assertEqual(offset[3:], [icon_zoom - 1, 0.95, icon_zoom, 1.35])

    def test_marker_size_scales_icons_and_circles(self):
        from apps.layers.share_style import build_layer_paint_layers

        owner = get_user_model().objects.create_user("msize", "msize@example.com", "pw-12345!")
        base = {
            "owner": owner,
            "schema_name": "layers_data",
            "geometry_type": LayerInfo.GeometryType.POINT,
            "feature_count": 80,
        }
        icon_default = LayerInfo.objects.create(
            **base,
            name="Icon default",
            table_name="layer_" + "c" * 32,
            style={"color": "#0F2D53", "marker": {"type": "icon", "icon": "gl-metro"}},
        )
        icon_large = LayerInfo.objects.create(
            **base,
            name="Icon large",
            table_name="layer_" + "d" * 32,
            style={
                "color": "#0F2D53",
                "marker": {"type": "icon", "icon": "gl-metro", "size": 2},
            },
        )
        circle_default = LayerInfo.objects.create(
            **base,
            name="Circle default",
            table_name="layer_" + "0" * 32,
            style={"color": "#0F2D53", "marker": {"type": "circle", "size": 1}},
        )
        circle_large = LayerInfo.objects.create(
            **base,
            name="Circle large",
            table_name="layer_" + "e" * 32,
            style={"color": "#0F2D53", "marker": {"type": "circle", "size": 1.5}},
        )
        def symbol_of(layer):
            layers = build_layer_paint_layers(layer=layer, source_id="s")[0]
            return next(item for item in layers if item["id"].endswith("-symbol"))

        default_size = symbol_of(icon_default)["layout"]["icon-size"]
        large_size = symbol_of(icon_large)["layout"]["icon-size"]
        circle_base = build_layer_paint_layers(layer=circle_default, source_id="s")[0][0][
            "paint"
        ]["circle-radius"]
        circle_radius = build_layer_paint_layers(layer=circle_large, source_id="s")[0][0][
            "paint"
        ]["circle-radius"]
        self.assertEqual(default_size[0], "interpolate")
        self.assertEqual(large_size[0], "interpolate")
        self.assertEqual(circle_radius[0], "interpolate")
        # Stop values are scaled in place (zoom must stay top-level for Mapbox).
        self.assertAlmostEqual(large_size[4], default_size[4] * 2, places=4)
        self.assertAlmostEqual(circle_radius[4], circle_base[4] * 1.5, places=4)

    def test_icon_by_category_sizes_use_match_inside_zoom_stops(self):
        from apps.layers.share_style import build_layer_paint_layers

        owner = get_user_model().objects.create_user("isz", "isz@example.com", "pw-12345!")
        layer = LayerInfo.objects.create(
            owner=owner,
            name="Sized icons",
            schema_name="layers_data",
            table_name="layer_" + "9" * 32,
            geometry_type=LayerInfo.GeometryType.POINT,
            feature_count=80,
            style={
                "color": "#0F2D53",
                "marker": {
                    "type": "icon",
                    "icon": "gl-poi",
                    "size": 1,
                    "iconBy": {
                        "field": "station_type",
                        "default": "gl-poi",
                        "categories": {
                            "metro": {"icon": "gl-metro", "size": 2},
                            "bus": {"icon": "gl-bus", "size": 0.5},
                        },
                    },
                },
            },
            attribute_schema=[{"name": "station_type", "type": "text"}],
        )
        layers = build_layer_paint_layers(layer=layer, source_id="s")[0]
        symbol = next(item for item in layers if item["id"].endswith("-symbol"))
        icon_size = symbol["layout"]["icon-size"]
        self.assertEqual(icon_size[0], "interpolate")
        self.assertEqual(icon_size[2], ["zoom"])
        first_stop = icon_size[4]
        self.assertEqual(first_stop[0], "match")
        self.assertEqual(first_stop[1], ["to-string", ["get", "station_type"]])
        # metro=2x, bus=0.5x relative to the density stop baseline.
        metro_idx = first_stop.index("metro")
        bus_idx = first_stop.index("bus")
        self.assertAlmostEqual(first_stop[metro_idx + 1] / first_stop[bus_idx + 1], 4.0, places=4)
        self.assertEqual(symbol["layout"]["icon-image"][0], "match")

    def test_label_font_matches_each_glyph_server(self):
        from apps.layers.share_style import (
            MAPBOX_LABEL_FONT,
            MAPLIBRE_GLYPHS,
            MAPLIBRE_LABEL_FONT,
            build_layer_paint_layers,
        )
        from apps.shares.style import build_share_document

        owner = get_user_model().objects.create_user("font", "font@example.com", "pw-12345!")
        layer = LayerInfo.objects.create(
            owner=owner,
            name="Named stops",
            schema_name="layers_data",
            table_name="layer_" + "6" * 32,
            geometry_type=LayerInfo.GeometryType.POINT,
            label_config={"field": "name"},
            attribute_schema=[{"name": "name", "type": "text"}],
        )

        def label_font(layers):
            return next(item for item in layers if item["id"].endswith("-label"))["layout"][
                "text-font"
            ]

        # Share styles ship MapLibre glyphs, so their labels use a font that server has.
        link = ShareLink.objects.create(layer=layer, created_by=owner)
        doc = build_share_document(link, tiles_url_for_layer=lambda _id: "http://t/{z}/{x}/{y}.pbf")
        self.assertEqual(doc["glyphs"], MAPLIBRE_GLYPHS)
        self.assertEqual(label_font(doc["layers"]), MAPLIBRE_LABEL_FONT)
        # The Mapbox builder renders with Mapbox glyphs and its own font stack.
        builder_layers = build_layer_paint_layers(
            layer=layer, source_id="s", label_font=MAPBOX_LABEL_FONT
        )[0]
        self.assertEqual(label_font(builder_layers), MAPBOX_LABEL_FONT)

    def test_style_legend_from_color_and_icon_by(self):
        from apps.layers.share_style import build_style_legend

        legend = build_style_legend(
            {
                "color": "#888888",
                "colorBy": {
                    "field": "station_type",
                    "default": "#888888",
                    "categories": {"underground": "#2563eb", "surface": "#16a34a"},
                },
                "marker": {
                    "type": "icon",
                    "icon": "gl-station",
                    "iconBy": {
                        "field": "station_type",
                        "default": "gl-station",
                        "categories": {
                            "underground": "gl-underground",
                            "surface": "gl-station",
                        },
                    },
                },
            },
            title="Stations",
        )
        self.assertEqual(legend["title"], "Stations")
        self.assertEqual(legend["field"], "station_type")
        self.assertEqual(len(legend["items"]), 2)
        by_label = {item["label"]: item for item in legend["items"]}
        self.assertEqual(by_label["underground"]["color"], "#2563eb")
        self.assertEqual(by_label["underground"]["icon"], "gl-underground")
        self.assertEqual(by_label["underground"]["swatch"], "icon")
        self.assertEqual(
            set(by_label["underground"].keys()),
            {"label", "color", "swatch", "icon"},
        )
        self.assertIsNone(
            build_style_legend({"color": "#0F2D53", "marker": {"type": "circle"}})
        )
        line_legend = build_style_legend(
            {
                "colorBy": {
                    "field": "metro_line",
                    "categories": {"Blue": "#2563eb", "Green": "#16a34a"},
                }
            },
            title="Metro Lines",
            geometry_type="LineString",
        )
        self.assertEqual(line_legend["items"][0]["swatch"], "line")

        # Split fields: icon-shape rows only (colors live on the line layer).
        split = build_style_legend(
            {
                "color": "#0F2D53",
                "colorBy": {
                    "field": "metro_line",
                    "categories": {"Red line": "#dc2626", "Blue line": "#2563eb"},
                },
                "marker": {
                    "type": "icon",
                    "icon": "gl-metro",
                    "iconBy": {
                        "field": "station_type",
                        "categories": {
                            "At Grade": "gl-station",
                            "Deep Underground": "gl-triangle",
                        },
                    },
                },
            },
            title="Metro Stations",
            geometry_type="Point",
        )
        self.assertEqual(split["field"], "station_type")
        self.assertEqual(len(split["items"]), 2)
        self.assertEqual(split["items"][0]["swatch"], "icon")
        self.assertEqual(split["items"][0]["icon"], "gl-station")
        self.assertEqual(split["items"][0]["color"], "#0F2D53")
        self.assertEqual(
            set(split["items"][0].keys()),
            {"label", "color", "swatch", "icon"},
        )



# ---------------------------------------------------------------------------------------------
# PostGIS-only: the real SQL tile function (migration 0003) and the load-test fixture
# ---------------------------------------------------------------------------------------------
@skipUnless(connection.vendor == "postgresql", "needs PostGIS (layers_data.geolayers_tile)")
class GeolayersTileFunctionTests(TestCase):
    table = "layer_" + "c" * 32

    def setUp(self):
        with connection.cursor() as cursor:
            cursor.execute("CREATE SCHEMA IF NOT EXISTS layers_data")
            cursor.execute(
                f'CREATE TABLE layers_data."{self.table}" (id serial PRIMARY KEY, name text, '
                "geom geometry(MultiPoint, 4326))"
            )
            cursor.execute(
                f'INSERT INTO layers_data."{self.table}" (name, geom) VALUES '
                "('a', ST_Multi(ST_SetSRID(ST_MakePoint(46.7, 24.7), 4326)))"
            )

    def _tile(self, z, x, y, params):
        with connection.cursor() as cursor:
            cursor.execute("SELECT layers_data.geolayers_tile(%s, %s, %s, %s::json)", [z, x, y, json.dumps(params)])
            value = cursor.fetchone()[0]
        return bytes(value) if value is not None else None

    def test_returns_mvt_named_after_table_with_properties(self):
        tile = self._tile(0, 0, 0, {"layer": self.table})
        self.assertTrue(tile)
        self.assertIn(self.table.encode(), tile)  # MVT layer name = table name (= source-layer)
        self.assertIn(b"name", tile)  # attribute columns become properties

    def test_tile_without_data_is_empty(self):
        self.assertFalse(self._tile(10, 300, 400, {"layer": self.table}))  # over the Atlantic

    def test_rejects_non_layer_tables_and_injection(self):
        for params in (
            {},
            {"layer": "spatial_ref_sys"},
            {"layer": "layer_" + "d" * 32},  # well-formed but missing
            {"layer": f'{self.table}"; DROP TABLE layers_data."{self.table}'},
        ):
            self.assertIsNone(self._tile(0, 0, 0, params), params)
        self.assertTrue(self._tile(0, 0, 0, {"layer": self.table}))  # table survived


@skipUnless(connection.vendor == "postgresql", "fixture creates a PostGIS table")
class LoadtestFixtureCommandTests(TestCase):
    def test_creates_real_layer_and_share_link_then_cleans_up(self):
        out = StringIO()
        call_command("tile_loadtest_fixture", "--points", "50", stdout=out)
        data = json.loads(out.getvalue())
        layer = LayerInfo.objects.get(table_name=data["layer_table"])
        self.assertEqual(layer.feature_count, 50)
        self.assertEqual(check_link_status(ShareLink.objects.get(token=data["share_token"])), "")

        call_command("tile_loadtest_fixture", "--cleanup", stdout=StringIO())
        self.assertFalse(LayerInfo.objects.filter(pk=layer.pk).exists())
        with connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass(%s)", [f"layers_data.{data['layer_table']}"])
            self.assertIsNone(cursor.fetchone()[0])
