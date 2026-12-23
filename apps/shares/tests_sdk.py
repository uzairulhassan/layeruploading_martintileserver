"""The map script external apps load from ``/sdk/<version>/`` (``public/sdk``).

Its behaviour is tested by ``sdk_tests/sdk.test.mjs``. Here: it is served to any
origin, and every released version still understands what GeoLayers sends.
"""
import json
import re

from django.conf import settings
from django.test import SimpleTestCase

from apps.layers.share_style import GEOLAYERS_ICON_IDS, role_visible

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
