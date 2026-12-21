import json
from datetime import timedelta
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.db import connection
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.roles import ensure_user_role
from apps.layers.models import LayerInfo, LayerShare
from apps.layers.share_style import MAPLIBRE_GLYPHS, role_visible
from apps.layers.tile_auth import authorize_tile_request
from apps.maps.models import MapLayer, MapProject, MapShare

from .models import ShareLink, ShareLinkChange, ShareLinkUsage
from .policy import hash_edit_key
from .style import build_share_document

SECRET = "test-geolayers-secret"
TABLE_A = "layer_" + "a" * 32
TABLE_B = "layer_" + "b" * 32
TABLE_C = "layer_" + "c" * 32
KEY = "glk_test-key"


class Fixture(TestCase):
    """Owner with a line layer (A), an icon point layer with labels (B) and a map holding both."""

    def setUp(self):
        users = get_user_model().objects
        self.owner = users.create_user("owner", "owner@example.com", "pw-12345!")
        self.other = users.create_user("other", "other@example.com", "pw-12345!")
        role = ensure_user_role()
        self.owner.roles.add(role)
        self.other.roles.add(role)
        self.layer_a = LayerInfo.objects.create(
            owner=self.owner,
            name="Roads",
            schema_name="layers_data",
            table_name=TABLE_A,
            geometry_type=LayerInfo.GeometryType.LINESTRING,
            bounds=[46.5, 24.5, 47.0, 25.0],
            style={"color": "#112233"},
        )
        self.layer_b = LayerInfo.objects.create(
            owner=self.owner,
            name="Stops",
            schema_name="layers_data",
            table_name=TABLE_B,
            geometry_type=LayerInfo.GeometryType.POINT,
            bounds=[46.6, 24.6, 46.8, 24.8],
            style={"color": "#0F2D53", "opacity": 0.6, "marker": {"type": "icon", "icon": "gl-bus"}},
            label_config={"field": "name"},
            attribute_schema=[{"name": "name", "type": "text"}],
        )
        self.map = MapProject.objects.create(owner=self.owner, name="Ops map")
        self.ml_a = MapLayer.objects.create(map=self.map, layer=self.layer_a, order=0)
        self.ml_b = MapLayer.objects.create(map=self.map, layer=self.layer_b, order=1)
        self.factory = RequestFactory()

    def map_link(self, **kwargs):
        return ShareLink.objects.create(map=self.map, created_by=self.owner, **kwargs)

    def layer_link(self, layer=None, **kwargs):
        return ShareLink.objects.create(layer=layer or self.layer_b, created_by=self.owner, **kwargs)

    def editable(self, link):
        link.edit_key_hash = hash_edit_key(KEY)
        link.edit_key_hint = KEY[:8]
        link.save(update_fields=["edit_key_hash", "edit_key_hint"])
        return link

    def decide(self, uri):
        request = self.factory.get("/tiles-auth/validate/")
        request.user = AnonymousUser()
        return authorize_tile_request(request, uri)

    def doc(self, link):
        return build_share_document(link, tiles_url_for_layer=lambda layer_id: f"http://t/{layer_id}/{{z}}/{{x}}/{{y}}.pbf")


class VisibilityRuleTests(TestCase):
    def test_role_rule(self):
        on = {"visible": True, "show_labels": True, "show_icons": True}
        self.assertTrue(role_visible("label", on))
        self.assertFalse(role_visible("label", {**on, "show_labels": False}))
        self.assertTrue(role_visible("marker-icon", on))
        self.assertFalse(role_visible("marker-plain", on))
        self.assertTrue(role_visible("marker-plain", {**on, "show_icons": False}))
        self.assertFalse(role_visible("marker-dot", {**on, "show_icons": False}))
        self.assertFalse(role_visible("feature", {**on, "visible": False}))
        self.assertTrue(role_visible("outline", {**on, "show_labels": False, "show_icons": False}))


@override_settings(TILE_AUTH_SHARED_SECRET=SECRET, MARTIN_LAYER_FUNCTION="geolayers_tile")
class ShareTileAuthTests(Fixture):
    def test_layer_link_serves_only_its_layer(self):
        link = self.layer_link()
        ok = self.decide(f"/s/{link.token}/{self.layer_b.id}/3/4/5.pbf")
        self.assertEqual((ok.status, ok.layer_table), (204, TABLE_B))
        self.assertNotIn(link.token, ok.token_label)
        self.assertEqual(self.decide(f"/s/{link.token}/{self.layer_a.id}/3/4/5.pbf").reason, "forbidden")

    def test_refusals_carry_reason(self):
        expired = self.layer_link(expires_at=timezone.now() - timedelta(minutes=1))
        blocked = self.layer_link(is_blocked=True)
        cases = {
            f"/s/does-not-exist/{self.layer_b.id}/3/4/5.pbf": "not_found",
            f"/s/{expired.token}/{self.layer_b.id}/3/4/5.pbf": "expired",
            f"/s/{blocked.token}/{self.layer_b.id}/3/4/5.pbf": "blocked",
        }
        for uri, reason in cases.items():
            decision = self.decide(uri)
            self.assertEqual((decision.status, decision.reason), (403, reason), uri)

    def test_revoked_link_stops_on_next_tile(self):
        link = self.layer_link()
        uri = f"/s/{link.token}/{self.layer_b.id}/3/4/5.pbf"
        self.assertEqual(self.decide(uri).status, 204)
        link.delete()
        self.assertEqual(self.decide(uri).reason, "not_found")

    def test_map_link_serves_visible_layers_only(self):
        self.ml_a.visible = False
        self.ml_a.save(update_fields=["visible"])
        link = self.map_link()
        self.assertEqual(self.decide(f"/s/{link.token}/{self.layer_b.id}/3/4/5.pbf").status, 204)
        self.assertEqual(self.decide(f"/s/{link.token}/{self.layer_a.id}/3/4/5.pbf").status, 403)
        # An editable link also serves hidden layers, so an app can switch them on.
        self.editable(link)
        self.assertEqual(self.decide(f"/s/{link.token}/{self.layer_a.id}/3/4/5.pbf").status, 204)

    def test_map_link_publishes_shared_layers_only_with_owner_consent(self):
        """C1/C2: a layer shared with the map owner needs allow_public_maps, and stops when unshared."""
        foreign = LayerInfo.objects.create(owner=self.other, name="Theirs", schema_name="layers_data", table_name=TABLE_C)
        share = LayerShare.objects.create(layer=foreign, shared_with=self.owner, shared_by=self.other)
        MapLayer.objects.create(map=self.map, layer=foreign, order=2)
        link = self.map_link()
        uri = f"/s/{link.token}/{foreign.id}/3/4/5.pbf"
        self.assertEqual(self.decide(uri).status, 403)
        self.assertNotIn(str(foreign.id), json.dumps(self.doc(link)))

        share.allow_public_maps = True
        share.save(update_fields=["allow_public_maps"])
        self.assertEqual(self.decide(uri).status, 204)

        share.delete()
        self.assertEqual(self.decide(uri).status, 403)
        self.assertNotIn(str(foreign.id), json.dumps(self.doc(link)))

    def test_in_app_map_share_grants_app_tiles_for_the_owners_layers(self):
        MapShare.objects.create(map=self.map, shared_with=self.other, shared_by=self.owner)
        request = self.factory.get("/tiles-auth/validate/")
        request.user = self.other
        decision = authorize_tile_request(request, f"/tiles/geolayers_tile/3/4/5?layer={TABLE_A}")
        self.assertEqual((decision.status, decision.layer_table), (204, TABLE_A))

    @skipUnless(connection.vendor == "postgresql", "usage upsert uses PostgreSQL ON CONFLICT")
    def test_usage_is_counted(self):
        link = self.layer_link()
        for _ in range(3):
            self.decide(f"/s/{link.token}/{self.layer_b.id}/3/4/5.pbf")
        self.assertEqual(ShareLinkUsage.objects.get(link=link).request_count, 3)
        link.refresh_from_db()
        self.assertIsNotNone(link.last_used_at)


class ShareDocumentTests(Fixture):
    def test_layer_document_shape(self):
        link = self.layer_link(show_labels=False)
        doc = self.doc(link)
        meta = doc["metadata"]
        self.assertEqual(doc["version"], 8)
        self.assertEqual(doc["glyphs"], MAPLIBRE_GLYPHS)
        self.assertEqual(meta["geolayers:kind"], "layer")
        self.assertFalse(meta["geolayers:editable"])
        self.assertEqual(meta["geolayers:required_icons"], ["gl-bus"])
        self.assertEqual(meta["geolayers:viewport"]["saved"], False)
        self.assertEqual(meta["geolayers:bounds"], [46.6, 24.6, 46.8, 24.8])
        (layer,) = meta["geolayers:layers"]
        self.assertEqual(layer["id"], str(self.layer_b.id))
        self.assertTrue(layer["has_labels"] and layer["has_icons"])
        self.assertFalse(layer["show_labels"])
        self.assertIn(f"layer-{self.layer_b.id}", doc["sources"])
        roles = {item["metadata"]["geolayers:role"]: item for item in doc["layers"] if "geolayers:layer_id" in item.get("metadata", {})}
        self.assertEqual(set(roles), {"marker-dot", "marker-icon", "marker-plain", "label"})
        self.assertEqual(roles["label"]["layout"]["visibility"], "none")
        self.assertEqual(roles["marker-icon"]["layout"]["visibility"], "visible")
        self.assertEqual(roles["marker-icon"]["paint"]["icon-opacity"][-1], 0.6)

    def test_map_document_uses_layer_opacity_unless_map_sets_one(self):
        """C3: the same layer looks the same in a layer link and a map link."""
        icon = lambda doc: next(i for i in doc["layers"] if i.get("metadata", {}).get("geolayers:role") == "marker-icon")  # noqa: E731
        stops = lambda doc: next(i for i in doc["metadata"]["geolayers:layers"] if i["name"] == "Stops")  # noqa: E731
        doc = self.doc(self.map_link())
        self.assertEqual(icon(doc)["paint"]["icon-opacity"][-1], 0.6)
        self.assertEqual((stops(doc)["opacity"], stops(doc)["effective_opacity"]), (None, 0.6))
        self.ml_b.opacity = 0.3
        self.ml_b.save(update_fields=["opacity"])
        doc = self.doc(self.map_link())
        self.assertEqual(icon(doc)["paint"]["icon-opacity"][-1], 0.3)
        self.assertEqual((stops(doc)["opacity"], stops(doc)["effective_opacity"]), (0.3, 0.3))

    def test_map_viewport_and_basemap(self):
        doc = self.doc(self.map_link())
        self.assertEqual(doc["metadata"]["geolayers:viewport"]["saved"], False)
        self.assertEqual(doc["metadata"]["geolayers:bounds"], [46.5, 24.5, 47.0, 25.0])
        self.assertEqual(doc["metadata"]["geolayers:basemap"], "streets")
        self.map.center_lng, self.map.center_lat, self.map.zoom = 46.7, 24.7, 11
        self.map.basemap_style = "mapbox://styles/mapbox/satellite-streets-v12"
        self.map.save()
        doc = self.doc(self.map_link())
        self.assertEqual(doc["metadata"]["geolayers:viewport"], {"center": [46.7, 24.7], "zoom": 11, "saved": True})
        self.assertEqual(doc["metadata"]["geolayers:basemap"], "satellite")

    def test_hidden_layers_only_in_editable_map_documents(self):
        self.ml_a.visible = False
        self.ml_a.save(update_fields=["visible"])
        link = self.map_link()
        self.assertEqual([item["name"] for item in self.doc(link)["metadata"]["geolayers:layers"]], ["Stops"])
        self.editable(link)
        layers = self.doc(link)["metadata"]["geolayers:layers"]
        self.assertEqual([(item["name"], item["visible"]) for item in layers], [("Roads", False), ("Stops", True)])

    def test_revision_changes_with_content(self):
        link = self.map_link()
        first = self.doc(link)["metadata"]["geolayers:revision"]
        self.assertEqual(first, self.doc(link)["metadata"]["geolayers:revision"])
        self.layer_a.style = {"color": "#ff0000"}
        self.layer_a.save(update_fields=["style"])
        self.assertNotEqual(first, self.doc(link)["metadata"]["geolayers:revision"])


class PublicEndpointTests(Fixture):
    def test_document_endpoint_with_etag_and_cors(self):
        link = self.map_link()
        res = self.client.get(f"/s/{link.token}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Access-Control-Allow-Origin"], "*")
        self.assertEqual(res["Cache-Control"], "no-cache")
        doc = res.json()
        self.assertEqual(
            doc["sources"][f"layer-{self.layer_a.id}"]["tiles"],
            [f"http://testserver/s/{link.token}/{self.layer_a.id}/{{z}}/{{x}}/{{y}}.pbf"],
        )
        again = self.client.get(f"/s/{link.token}", HTTP_IF_NONE_MATCH=res["ETag"])
        self.assertEqual(again.status_code, 304)

    def test_document_refusals(self):
        self.assertEqual(self.client.get("/s/nope").status_code, 404)
        expired = self.layer_link(expires_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.client.get(f"/s/{expired.token}").status_code, 410)
        blocked = self.layer_link(is_blocked=True)
        self.assertEqual(self.client.get(f"/s/{blocked.token}").status_code, 403)

    def _patch(self, link, body, key=KEY):
        return self.client.patch(
            f"/s/{link.token}/display", json.dumps(body), content_type="application/json", HTTP_X_GEOLAYERS_EDIT_KEY=key
        )

    def test_display_needs_a_valid_key(self):
        link = self.map_link()
        self.assertEqual(self.client.get(f"/s/{link.token}/display").status_code, 403)
        self.editable(link)
        self.assertEqual(self.client.get(f"/s/{link.token}/display", HTTP_X_GEOLAYERS_EDIT_KEY="glk_wrong").status_code, 403)
        res = self.client.get(f"/s/{link.token}/display", HTTP_X_GEOLAYERS_EDIT_KEY=KEY)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["layers"][0], {
            "id": str(self.layer_a.id), "visible": True, "show_labels": True, "show_icons": True, "opacity": None,
        })
        self.assertEqual(self.client.options(f"/s/{link.token}/display").status_code, 204)

    def test_map_display_saves_to_the_map(self):
        link = self.editable(self.map_link())
        res = self._patch(link, {"layers": {str(self.layer_b.id): {"show_labels": False, "visible": False, "opacity": 0.25}}})
        self.assertEqual(res.status_code, 200, res.content)
        self.ml_b.refresh_from_db()
        self.assertEqual((self.ml_b.visible, self.ml_b.show_labels, self.ml_b.opacity), (False, False, 0.25))
        self.assertEqual(ShareLinkChange.objects.filter(link=link).count(), 3)
        # GeoLayers' builder reads the same row.
        api = APIClient()
        api.force_authenticate(self.owner)
        row = next(r for r in api.get(f"/api/maps/{self.map.id}/").json()["map_layers"] if r["id"] == self.ml_b.id)
        self.assertEqual((row["visible"], row["show_labels"]), (False, False))

    def test_display_validation(self):
        link = self.editable(self.map_link())
        lid = str(self.layer_b.id)
        for body in (
            {},
            {"layers": {lid: {"opacity": 7}}},
            {"layers": {lid: {"visible": "yes"}}},
            {"layers": {lid: {"color": "red"}}},
            {"layers": {"00000000-0000-0000-0000-000000000000": {"visible": True}}},
        ):
            self.assertEqual(self._patch(link, body).status_code, 400, body)
        self.ml_b.refresh_from_db()
        self.assertTrue(self.ml_b.visible)

    def test_layer_display_saves_to_the_link_only(self):
        link = self.editable(self.layer_link())
        lid = str(self.layer_b.id)
        self.assertEqual(self._patch(link, {"layers": {lid: {"visible": False}}}).status_code, 400)
        self.assertEqual(self._patch(link, {"layers": {lid: {"show_icons": False}}}).status_code, 200)
        link.refresh_from_db()
        self.assertFalse(link.show_icons)
        self.ml_b.refresh_from_db()
        self.assertTrue(self.ml_b.show_icons)

    @override_settings(SHARE_EDIT_RATE_PER_MINUTE=2)
    def test_display_writes_are_rate_limited(self):
        link = self.editable(self.layer_link())
        lid = str(self.layer_b.id)
        codes = [self._patch(link, {"layers": {lid: {"show_icons": bool(i % 2)}}}).status_code for i in range(3)]
        self.assertEqual(codes, [200, 200, 429])


@override_settings(SHARE_PUBLIC_BASE_URL="https://maps.example.test")
class ShareLinkApiTests(Fixture):
    def setUp(self):
        super().setUp()
        self.api = APIClient()
        self.api.force_authenticate(self.owner)

    def test_create_returns_key_once_and_public_url(self):
        res = self.api.post("/api/share-links/", {"map": str(self.map.id), "label": " Ops ", "editable": True}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        body = res.json()
        link = ShareLink.objects.get(pk=body["id"])
        self.assertEqual(body["url"], f"https://maps.example.test/s/{link.token}")
        self.assertEqual(body["label"], "Ops")
        self.assertTrue(body["edit_key"].startswith("glk_"))
        self.assertTrue(body["editable"])
        self.assertEqual(body["edit_key_hint"], body["edit_key"][:8])
        self.assertEqual(body["layer_count"], 2)
        listed = self.api.get(f"/api/share-links/?map={self.map.id}").json()
        self.assertEqual(len(listed), 1)
        self.assertNotIn("edit_key", listed[0])
        self.assertNotIn("token", listed[0])

    def test_rotate_and_remove_key(self):
        link_id = self.api.post("/api/share-links/", {"layer": str(self.layer_b.id), "editable": True}, format="json").json()["id"]
        old = ShareLink.objects.get(pk=link_id).edit_key_hash
        rotated = self.api.post(f"/api/share-links/{link_id}/edit-key/")
        self.assertEqual(rotated.status_code, 201)
        self.assertNotEqual(ShareLink.objects.get(pk=link_id).edit_key_hash, old)
        self.assertEqual(self.api.delete(f"/api/share-links/{link_id}/edit-key/").status_code, 204)
        self.assertFalse(ShareLink.objects.get(pk=link_id).editable)

    def test_validation_and_ownership(self):
        self.assertEqual(self.api.post("/api/share-links/", {}, format="json").status_code, 400)
        both = {"map": str(self.map.id), "layer": str(self.layer_a.id)}
        self.assertEqual(self.api.post("/api/share-links/", both, format="json").status_code, 400)
        past = {"layer": str(self.layer_a.id), "expires_at": (timezone.now() - timedelta(days=1)).isoformat()}
        self.assertEqual(self.api.post("/api/share-links/", past, format="json").status_code, 400)

        link = self.map_link()
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.post("/api/share-links/", {"map": str(self.map.id)}, format="json").status_code, 403)
        self.assertEqual(self.api.get(f"/api/share-links/?map={self.map.id}").json(), [])
        self.assertEqual(self.api.delete(f"/api/share-links/{link.id}/").status_code, 404)

    def test_rename_and_revoke(self):
        link = self.map_link()
        res = self.api.patch(f"/api/share-links/{link.id}/", {"label": "Renamed"}, format="json")
        self.assertEqual(res.json()["label"], "Renamed")
        self.assertEqual(self.api.patch(f"/api/share-links/{link.id}/", {"editable": True}, format="json").status_code, 400)
        self.assertEqual(self.api.delete(f"/api/share-links/{link.id}/").status_code, 204)
        self.assertFalse(ShareLink.objects.filter(pk=link.pk).exists())
