"""The map script external apps load from ``/sdk/<version>/`` (``public/sdk``).

Its behaviour is tested by ``sdk_tests/sdk.test.mjs``. Here: it is served to any
origin, and every released version still understands what GeoLayers sends.
"""
import json
import re

from django.conf import settings
from django.test import SimpleTestCase

from apps.layers.models import LayerInfo
from apps.layers.share_style import (
    GEOLAYERS_ICON_IDS,
    build_layer_paint_layers,
    cap_opacity,
    effective_opacity,
    role_visible,
)

SDK_DIR = settings.BASE_DIR / "public" / "sdk"
VERSIONS = ("next", "v1")


class SdkTests(SimpleTestCase):
    def test_served_to_any_origin_and_always_revalidated(self):
        for version in VERSIONS:
            for name in ("geolayers.js", "main.js", "geolayers.css", "demo.html"):
                with self.subTest(version=version, name=name):
                    response = self.client.get(f"/sdk/{version}/{name}")
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response["Access-Control-Allow-Origin"], "*")
                    self.assertIn("max-age=0", response["Cache-Control"])
                    response.close()

    def test_every_version_draws_every_icon(self):
        for version in VERSIONS:
            source = (SDK_DIR / version / "icons.js").read_text(encoding="utf-8")
            with self.subTest(version=version):
                self.assertEqual(re.findall(r"id: '(gl-[a-z-]+)'", source), list(GEOLAYERS_ICON_IDS))
                self.assertEqual(re.findall(r"^  '(gl-[a-z-]+)': draw", source, re.M), list(GEOLAYERS_ICON_IDS))

    def test_switches_follow_the_shared_rule(self):
        rule = json.loads((settings.BASE_DIR / "sdk_tests" / "role_visibility.json").read_text(encoding="utf-8"))
        for case in rule["cases"]:
            with self.subTest(switches=case["switches"]):
                shown = [role for role in rule["roles"] if role_visible(role, case["switches"])]
                self.assertEqual(shown, case["shown"])

    def test_opacity_follows_the_shared_rule(self):
        rule = json.loads((settings.BASE_DIR / "sdk_tests" / "opacity.json").read_text(encoding="utf-8"))
        for case in rule["cases"]:
            with self.subTest(full=case["full"], opacity=case["opacity"]):
                self.assertEqual(cap_opacity(case["full"], case["opacity"]), case["drawn"])

    def test_a_viewer_can_draw_any_opacity_like_geolayers_does(self):
        """Capping ``geolayers:full_opacity`` gives what GeoLayers draws once that opacity is saved."""
        for geometry in LayerInfo.GeometryType.values:
            for count in (10, 300, 1000, 9000):
                layer = LayerInfo(geometry_type=geometry, feature_count=count, table_name="layer_x")
                style = {"marker": {"type": "icon", "icon": "gl-bus"}}
                unset, _, _ = build_layer_paint_layers(layer=layer, source_id="s", style=style)
                saved, _, _ = build_layer_paint_layers(layer=layer, source_id="s", style=style, opacity=0.5)
                with self.subTest(geometry=geometry, count=count):
                    self.assertTrue(any("geolayers:full_opacity" in spec["metadata"] for spec in unset))
                    for before, after in zip(unset, saved, strict=True):
                        full = before["metadata"].get("geolayers:full_opacity", {})
                        capped = {name: cap_opacity(value, 0.5) for name, value in full.items()}
                        self.assertEqual({**before["paint"], **capped}, after["paint"])

    def test_sliders_start_at_what_is_drawn(self):
        def shown(geometry, style, opacity=None):
            return effective_opacity(LayerInfo(geometry_type=geometry, feature_count=10), style, opacity)

        self.assertEqual(shown("Point", {}), 1)
        self.assertEqual(shown("LineString", {}), 0.95)
        self.assertEqual(shown("Polygon", {}), 0.45)
        self.assertEqual(shown("Polygon", {"opacity": 0.7}), 0.7)
        self.assertEqual(shown("Polygon", {"opacity": 0.7}, 0.2), 0.2)
        self.assertEqual(shown("Polygon", {"opacity": 0.7, "useSourceColors": True}), 1)
