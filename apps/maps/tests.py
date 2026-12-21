from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.roles import ensure_user_role
from apps.layers.models import LayerInfo, LayerShare

from .models import MapLayer, MapProject
from .stack_order import apply_recommended_stack_order, geometry_stack_rank

class MapLayerStyleLayersApiTests(TestCase):
    """In-app map builder consumes ``style_layers`` from the same paint builder as shares."""

    def setUp(self):
        self.owner = get_user_model().objects.create_user("styleowner", "styleowner@example.com", "pw-12345!")
        self.layer = LayerInfo.objects.create(
            owner=self.owner,
            name="Styled",
            schema_name="layers_data",
            table_name="layer_" + "f" * 32,
            geometry_type=LayerInfo.GeometryType.LINESTRING,
            style={"color": "#112233", "opacity": 0.7, "strokeWidth": 4},
        )
        self.map = MapProject.objects.create(owner=self.owner, name="Style map")
        self.map_layer = MapLayer.objects.create(
            map=self.map, layer=self.layer, order=0, visible=True, opacity=0.5
        )
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def test_map_payload_includes_server_built_style_layers(self):
        body = self.client.get(f"/api/maps/{self.map.id}/").json()
        map_layer = body["map_layers"][0]
        self.assertTrue(map_layer["style_layers"])
        line = map_layer["style_layers"][0]
        self.assertEqual(line["id"], f"layer-{self.map_layer.id}-line")
        self.assertEqual(line["source"], f"src-{self.layer.id}")
        self.assertEqual(line["source-layer"], self.layer.table_name)
        self.assertEqual(line["paint"]["line-color"], "#112233")
        self.assertEqual(line["paint"]["line-opacity"], 0.5)
        self.assertEqual(line["paint"]["line-width"][0], "interpolate")
        self.assertEqual(map_layer["required_icons"], [])
        # No categorical style to no legend block.
        self.assertIsNone(map_layer["legend"])

    def test_map_payload_includes_server_built_legend(self):
        self.layer.style = {
            "colorBy": {
                "field": "metro_line",
                "categories": {"Blue": "#2563eb", "Green": "#16a34a"},
            }
        }
        self.layer.save(update_fields=["style"])
        body = self.client.get(f"/api/maps/{self.map.id}/").json()
        legend = body["map_layers"][0]["legend"]
        self.assertEqual(legend["title"], "Styled")
        self.assertEqual(legend["items"][0]["swatch"], "line")
        self.assertEqual(legend["items"][0]["color"], "#2563eb")

    def test_blank_map_opacity_inherits_the_layer_style(self):
        self.map_layer.opacity = None
        self.map_layer.save(update_fields=["opacity"])
        map_layer = self.client.get(f"/api/maps/{self.map.id}/").json()["map_layers"][0]
        self.assertIsNone(map_layer["opacity"])
        self.assertEqual(map_layer["effective_opacity"], 0.7)
        self.assertEqual(map_layer["style_layers"][0]["paint"]["line-opacity"], 0.7)
        self.assertTrue(map_layer["available"])


class MapLayerUpdateTests(TestCase):
    """PATCH /api/maps/<id>/layers/<id>/ validates every field it saves."""

    def setUp(self):
        self.owner = get_user_model().objects.create_user("patcher", "patcher@example.com", "pw-12345!")
        self.owner.roles.add(ensure_user_role())
        self.layer = LayerInfo.objects.create(
            owner=self.owner,
            name="Stops",
            schema_name="layers_data",
            table_name="layer_" + "9" * 32,
            geometry_type=LayerInfo.GeometryType.POINT,
            style={"marker": {"type": "icon", "icon": "gl-bus"}},
            label_config={"field": "name"},
        )
        self.map = MapProject.objects.create(owner=self.owner, name="Patch map")
        self.map_layer = MapLayer.objects.create(map=self.map, layer=self.layer, order=0)
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.url = f"/api/maps/{self.map.id}/layers/{self.map_layer.id}/"

    def test_rejects_out_of_range_and_wrong_types(self):
        for payload in ({"opacity": 7}, {"opacity": "abc"}, {"visible": "maybe"}, {"order": -1}, {"style_override": [1]}):
            self.assertEqual(self.client.patch(self.url, payload, format="json").status_code, 400, payload)
        self.map_layer.refresh_from_db()
        self.assertIsNone(self.map_layer.opacity)

    def test_saves_display_switches_and_changes_revision(self):
        before = self.client.get(f"/api/maps/{self.map.id}/revision/").json()["revision"]
        res = self.client.patch(self.url, {"show_labels": False, "show_icons": False, "opacity": 0.4}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertEqual((body["show_labels"], body["show_icons"], body["effective_opacity"]), (False, False, 0.4))
        self.assertTrue(body["has_labels"])
        self.assertTrue(body["has_icons"])
        roles = {item["metadata"]["geolayers:role"]: item["layout"]["visibility"] for item in body["style_layers"]}
        self.assertEqual(roles["label"], "none")
        self.assertEqual(roles["marker-icon"], "none")
        self.assertEqual(roles["marker-plain"], "visible")
        after = self.client.get(f"/api/maps/{self.map.id}/revision/").json()["revision"]
        self.assertNotEqual(before, after)

    def test_cannot_add_a_layer_the_map_owner_cannot_see(self):
        editor = get_user_model().objects.create_user("editor", "editor@example.com", "pw-12345!")
        editor.roles.add(ensure_user_role())
        own_layer = LayerInfo.objects.create(
            owner=editor, name="Private", schema_name="layers_data", table_name="layer_" + "8" * 32
        )
        self.map.shares.create(shared_with=editor, shared_by=self.owner, permission="edit")
        self.client.force_authenticate(editor)
        res = self.client.post(f"/api/maps/{self.map.id}/layers/", {"layer": str(own_layer.id)}, format="json")
        self.assertEqual(res.status_code, 403)
        LayerShare.objects.create(layer=own_layer, shared_with=self.owner, shared_by=editor)
        res = self.client.post(f"/api/maps/{self.map.id}/layers/", {"layer": str(own_layer.id)}, format="json")
        self.assertEqual(res.status_code, 201, res.content)

    def test_sharing_a_map_again_updates_the_share(self):
        other = get_user_model().objects.create_user("reader", "reader@example.com", "pw-12345!")
        url = f"/api/maps/{self.map.id}/share/"
        self.assertEqual(self.client.post(url, {"shared_with": other.id}, format="json").status_code, 201)
        res = self.client.post(url, {"shared_with": other.id, "permission": "edit"}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(list(self.map.shares.values_list("permission", flat=True)), ["edit"])


class MapStackOrderTests(TestCase):
    """Zones under routes under POIs: the recommended stack for clickability."""

    def setUp(self):
        self.owner = get_user_model().objects.create_user("stack", "stack@example.com", "pw-12345!")
        self.zone = LayerInfo.objects.create(
            owner=self.owner,
            name="Zone",
            schema_name="layers_data",
            table_name="layer_" + "1" * 32,
            geometry_type=LayerInfo.GeometryType.POLYGON,
        )
        self.route = LayerInfo.objects.create(
            owner=self.owner,
            name="Route",
            schema_name="layers_data",
            table_name="layer_" + "2" * 32,
            geometry_type=LayerInfo.GeometryType.LINESTRING,
        )
        self.poi = LayerInfo.objects.create(
            owner=self.owner,
            name="POI",
            schema_name="layers_data",
            table_name="layer_" + "3" * 32,
            geometry_type=LayerInfo.GeometryType.POINT,
        )
        self.map = MapProject.objects.create(owner=self.owner, name="Stack map")
        # Intentionally wrong order: POI at bottom, zone on top.
        MapLayer.objects.create(map=self.map, layer=self.poi, order=0)
        MapLayer.objects.create(map=self.map, layer=self.route, order=1)
        MapLayer.objects.create(map=self.map, layer=self.zone, order=2)
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def test_geometry_stack_rank(self):
        self.assertEqual(geometry_stack_rank("Polygon"), 0)
        self.assertEqual(geometry_stack_rank("LineString"), 1)
        self.assertEqual(geometry_stack_rank("Point"), 2)

    def test_apply_recommended_stack_order_api(self):
        res = self.client.post(f"/api/maps/{self.map.id}/apply-recommended-order/", {}, format="json")
        self.assertEqual(res.status_code, 200)
        by_name = {row["layer_detail"]["name"]: row["order"] for row in res.json()}
        self.assertLess(by_name["Zone"], by_name["Route"])
        self.assertLess(by_name["Route"], by_name["POI"])

    def test_apply_recommended_stack_order_helper(self):
        ordered = apply_recommended_stack_order(self.map)
        names = [ml.layer.name for ml in ordered]
        self.assertEqual(names, ["Zone", "Route", "POI"])
