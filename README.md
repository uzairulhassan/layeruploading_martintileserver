# GeoLayers: Shapefile Layer Uploading & Mapping Platform

Django + DRF app for uploading shapefiles into PostGIS, styling/sharing them,
and composing them into Mapbox GL maps. Vector tiles are served by the shared
Martin instance in `../geo_infra` (function source `geolayers_tile`).

## Stack

- **Django 5** + **DRF** + **SimpleJWT** (browser: HttpOnly session; API clients: JWT)
- **PostgreSQL / PostGIS** (shared `geolayers` DB from geo-infra)
- **GDAL / ogr2ogr** for shapefile import
- **Martin** (shared) for MVT via `layers_data.geolayers_tile`
- **Mapbox GL JS** for the map builder UI

## Architecture

```
apps/
  accounts/  User, roles, session + JWT auth
  layers/    Upload pipeline, LayerInfo, tile auth, paint builder
  maps/      Saved map compositions
  shares/    Share links (/s/<token>): document, display switches, edit keys
  core/      Template pages (dashboard, layers, maps)
```

Upload flow: `.zip` shapefile to `ogr2ogr` to `layers_data.layer_<uuid>` to
Martin `geolayers_tile?layer=` to Mapbox GL / share link `/s/<token>`.

**KML / KMZ:** one file can mix points, lines and polygons, so it becomes a
`LayerGroup` with one layer (and table) per geometry type present
(`apps/layers/kml_import.py`). Each feature keeps its KML colour in
`kml_color` / `kml_stroke` / `kml_width`; the layer style starts from the most
common KML style with `useSourceColors: true`, and users can restyle it.
`/api/layer-groups/` lists, renames, shares or deletes a whole upload;
`POST /api/maps/<id>/layers/ {"group": ...}` adds all of its layers. Needs GDAL's
LIBKML driver (`ogrinfo --formats | grep LIBKML`).

**Share links:** one revocable link type for a layer or a map, `/s/<token>`
(`apps/shares`). It returns a MapLibre style document whose metadata lists
every layer with its switches (`visible`, `show_labels`, `show_icons`, `opacity`) and
what can be switched. Tiles are `/s/<token>/<layer_id>/{z}/{x}/{y}.pbf`. Styles stay live;
revoke / expiry / block apply on the next request.

A link can carry an **edit key** (`glk_…`, stored hashed, shown once). Apps holding it can
`PATCH /s/<token>/display` with header `X-GeoLayers-Edit-Key`: a map link saves the switches
to the map itself (`MapLayer`), a layer link saves labels / icons on the link. Every change
is recorded in `ShareLinkChange` (admin). Owners manage links at `/api/share-links/`.

A map link shows the map owner's own layers, plus layers shared with the owner whose
owner ticked **Allow in their share links** (`LayerShare.allow_public_maps`). Unsharing a
layer removes it from the owner's map links at once.

## Map script for external apps

External apps show share links with one script this app serves at `/sdk/v1/geolayers.js`.
They load it from here, so a change reaches every app with a deploy and nobody is sent files.

| Path | What it is |
| --- | --- |
| `public/sdk/next/` | The source: plain JavaScript modules, no build step. Edit here |
| `public/sdk/v1/` | The released copy that apps use. Never edit it |
| `public/sdk/vendor/` | MapLibre GL JS, its Arabic text plugin and the Inter font |
| `integration/GeoTrakMap.jsx` | The React file to send a team |
| `sdk_tests/` | `node --test sdk_tests/sdk.test.mjs` (no install needed) |

To change the script:

1. Edit `public/sdk/next/` and try it at `/sdk/next/demo.html` with any share link.
2. Run `python scripts/release_sdk.py`, which copies `next/` to `v1/`.
3. Commit and deploy. Apps get it the next time their page loads.

To try a change on the server first, deploy after step 1: `/sdk/next/` changes and `/sdk/v1/` does not.
To undo a release, revert its commit and deploy.

In `v1`, add options, methods and fields freely but never remove or rename one, and keep
sending what it reads from `/s/<token>`. A breaking change goes in a new `public/sdk/v2/`.
Keep old folders in `vendor/` while a version or an app uses them.

The style editor and map builder use `icons.js` and `popup.js` from `next/`
(`static/js/sdk_shared.js`), so icons and popups are the same everywhere. A new icon needs a
release before GeoLayers can offer it; `apps/shares/tests_sdk.py` fails until then.

### How an app uses it

Your app loads one script from GeoLayers and opens a **share link** with it. New features and
fixes arrive on their own the next time your page loads. There are no files to update.

You need:

- the script address: `http://139.162.60.105:8081/sdk/v1/geolayers.js`
- a share link: `http://139.162.60.105:8081/s/…`
- an edit key (`glk_…`), only if your users may save layer changes back to GeoLayers

#### Any web app

```html
<div id="map" style="height: 600px"></div>
<script src="http://139.162.60.105:8081/sdk/v1/geolayers.js"></script>
<script>
  GeoLayers.createMap('#map', { shareUrl: 'http://139.162.60.105:8081/s/…' })
    .then((map) => { /* see Methods */ })
    .catch((error) => console.warn(error.message))
</script>
```

The map fills its element, so give the element a height.

#### React

Copy `integration/GeoTrakMap.jsx` into your app. It needs only React.

```jsx
import { GeoTrakMap } from './GeoTrakMap'

<div style={{ height: 600 }}>
  <GeoTrakMap ref={mapRef} shareUrl="http://139.162.60.105:8081/s/…" onLayersChange={setLayers} />
</div>
```

Every option below is a prop, and `sdkUrl` changes the script address. The methods are on the ref (`mapRef.current.setLayerVisible(id, false)`),
and `mapRef.current.getHandle()` gives everything else, such as `map`. `onReady(handle)` is called once the
map is there. If GeoLayers can't be reached, `onError` is called, the rest of your app keeps
working, and the map appears when GeoLayers is back.

**Moving from the `geotrak-maps` folder?** Delete the folder, add `GeoTrakMap.jsx` and change the
import. Props and ref methods are the same. `maplibre-gl` can go too, unless your app uses it itself.

#### On a map your app already has

If your app has its own MapLibre GL JS map, add the layers to it instead:

```js
const layers = await GeoLayers.attach(map, { shareUrl, beforeId: 'my-first-layer' })
```

- **Your own content stays on top.** Markers always do. For map layers added before `attach`, pass the
  lowest one as `beforeId`; layers you add later go on top by themselves.
- **Your map's view is left alone** unless you pass `fitToLink: true`.
- **Label fonts** come from your map's `glyphs` server. If it has no `Noto Sans Regular`, name a font it does have:
  `labelFont: ['Open Sans Regular']`. A map without `glyphs` gets one set.
- **Arabic labels** need MapLibre's right-to-left plugin, once per page:
  `maplibregl.setRTLTextPlugin('http://139.162.60.105:8081/sdk/vendor/mapbox-gl-rtl-text-0.4.0/mapbox-gl-rtl-text.js', true)`

With Google Maps, Leaflet or another library, use `createMap`.

#### Options

| Option | Default | What it does |
| --- | --- | --- |
| `shareUrl` | none | The share link to open. Without it, `createMap` lets the user paste one and remembers it on the device |
| `editKey` | none | The link's edit key. Without it, `createMap` lets the user enter one |
| `refreshInterval` | `30000` | How often to check GeoLayers for changes, in ms. `0` turns it off |
| `popups` | `true` | Show a feature's details when it is clicked. Turn off if it clashes with your own clicks |
| `showLayerPanel` | `true` | The built-in layer panel. Turn off to use your own buttons with the methods below |
| `panelPosition` | `'bottom-left'` | `'top-left'`, `'top-right'`, `'bottom-left'` or `'bottom-right'` |
| `panelContainer` | none | An element of your page to put the panel in, instead of on the map |
| `fitToLink` | `true` (`attach`: `false`) | Move the map to the link's view when it opens |
| `onLayersChange(layers)` | none | Called with every layer's state after any change |
| `onError(error)` | none | A link failed to open or was revoked, or a save failed |

Only for `createMap` and React:

| Option | Default | What it does |
| --- | --- | --- |
| `showBrand` | `true` | The GeoTrak logo |
| `showSettings` | `true` | The settings button, for pasting a link and key |
| `showBasemaps` | `true` | The Streets / Satellite buttons |
| `basemapPosition` | `'top-right'` | A corner, as for `panelPosition`. Use a different corner from the panel |
| `basemapContainer` | none | An element of your page to put the buttons in |
| `onShareUrlChange(url)` | none | The user opened or cleared a link in settings |

Only for `attach`: `beforeId` and `labelFont`, described above.

#### Methods

Both functions return a promise of an object with:

| Method | What it does |
| --- | --- |
| `getLayers()` | All layers, bottom first |
| `setLayerVisible(id, on)` | Show or hide a layer |
| `setLabelsVisible(id, on)` | Show or hide its labels |
| `setIconsVisible(id, on)` | Icons, or plain dots |
| `setLayerOpacity(id, 0 to 1 or null)` | How strongly a layer is drawn. `null` goes back to what is set in GeoLayers |
| `canSave()` | `true` when changes are saved to GeoLayers |
| `refresh()` | Check GeoLayers for changes now |
| `setOptions(options)` | Change any option above |
| `setBasemap('streets' or 'satellite')` | `createMap` only |
| `remove()` | Take everything off the page |
| `map`, `maplibregl` | The MapLibre map, to draw your own content on it. `maplibregl` with `createMap` only |

The setters return a promise. With an edit key it resolves once GeoLayers has saved the change; if
that fails, the switch goes back and the promise rejects. Without a key, changes stay on the device.
A map link's key saves everything. A single-layer link's key saves labels and icons; the rest stays on the device.

A layer is `{ id, name, geometryType, visible, showLabels, showIcons, opacity, effectiveOpacity, hasLabels, hasIcons }`.

##### Your own buttons

```js
const map = await GeoLayers.createMap('#map', { shareUrl, showLayerPanel: false, onLayersChange: drawMyButtons })
myButton.onclick = () => map.setLayerVisible(layerId, false)
```

#### Good to know

- **HTTPS:** a page on `https://` can't load a script from an `http://` address. Until GeoLayers has HTTPS, this works on `http://` pages only.
- **Edit key:** a key in browser code can be read by everyone who can open your page, and lets them change what the link shows.
- **Content Security Policy:** if your app has one, allow the GeoLayers address for scripts, styles, fonts, images and connections, `blob:` for workers, and the basemap and label font hosts (`tile.openstreetmap.org`, `services.arcgisonline.com`, `demotiles.maplibre.org`).
- **Colours:** the controls use CSS variables on `.map-screen`, such as `--geotrak-brand`.

## Running with Docker (shared infrastructure)

```bash
# 1. Shared stack
cd ../geo_infra && docker compose up -d

# 2. This app (.env locally; on VPS use .env.prod contents as .env)
cd ../layeruploading_martintileserver
docker compose -f docker-compose.prod.yml up -d --build

# 3. After FIRST migrate (creates geolayers_tile function):
cd ../geo_infra && docker compose restart martin
```

Local live-reload: `docker compose up -d --build` (bind-mounts source).

| What | URL |
| --- | --- |
| App | http://&lt;host&gt;:8081 |
| Map builder tiles | http://&lt;host&gt;:8081/tiles/geolayers_tile/{z}/{x}/{y}?layer=layer_&lt;hex&gt; |
| Share link | http://&lt;host&gt;:8081/s/&lt;token&gt; |
| Map script | http://&lt;host&gt;:8081/sdk/v1/geolayers.js |
| Test page for share links | http://&lt;host&gt;:8081/sdk/v1/demo.html |
| Share link tiles | http://&lt;host&gt;:8081/s/&lt;token&gt;/&lt;layer_id&gt;/{z}/{x}/{y}.pbf |

`DATABASE_URL` password must equal `GEOLAYERS_DB_PASSWORD` in `geo_infra/.env`.
`TILE_AUTH_SHARED_SECRET` must equal `GEOLAYERS_TILE_AUTH_SHARED_SECRET` in `geo_infra/.env`.

## Environment files

| File | Use |
| --- | --- |
| `.env` | Local development (gitignored) |
| `.env.prod` | Production source of truth. Deploy its contents as `.env` on the VPS (gitignored) |

## Key variables

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | `postgis://geolayers_user:...@postgis:5432/geolayers` |
| `MAPBOX_ACCESS_TOKEN` | Mapbox GL basemap |
| `TILES_PUBLIC_URL` | Browser tiles base (default `/tiles`) |
| `TILE_AUTH_SHARED_SECRET` | Nginx auth_request secret (required when `DEBUG=False`) |
| `SHARE_LINK_MAX_TTL_DAYS` | Max days ahead for finite share-link expiry (default 365) |
| `SHARE_PUBLIC_BASE_URL` | Origin for copied share links, e.g. `https://maps.example.com` (blank = request host) |
| `SHARE_EDIT_RATE_PER_MINUTE` | Saved display changes per share link per minute (default 120) |
| `USE_TLS` | `True` once HTTPS terminates in front of `:8081` (Secure cookies + HSTS) |
| `THROTTLE_AUTH_*` / `AUTH_LOGIN_LOCKOUT_*` | Login/register abuse controls |
| `ALLOW_PUBLIC_SIGNUP` | `True` opens `/signup/` + `/api/auth/register/`; `False` keeps them closed |

## Auth model

1. Browser: `POST /api/auth/login/` sets `geolayers_sessionid` (HttpOnly) and returns `{ user }` only; UI APIs use session + CSRF via `Auth.apiFetch`.
2. API clients: `POST /api/auth/token/` + `/api/auth/token/refresh/` for JWT (Bearer).
3. Password change and logout blacklist outstanding refresh tokens; HTML `/logout/` is POST-only.
4. Public `/signup/` gated by `ALLOW_PUBLIC_SIGNUP`; roles carry upload / create-map / share permissions.
5. Abuse controls: Django throttles + login lockout; Nginx `limit_req` on `/api/auth/`.
6. Avatars are re-encoded before storage; share links stay capability URLs with revoke/block/expiry.

## Bootstrap

First account: open `/onetime/` (Admin + superuser). Public accounts use `/signup/` only when `ALLOW_PUBLIC_SIGNUP=True`.

## Production deploy (GitHub Actions)

Use **Actions to Deploy to production to Run workflow** on `main` after pushing. Pushes alone never deploy.
The runner verifies the release first. The VPS serializes deployments with `flock`, checks for local edits, and rejects a stale workflow SHA.
The SSH host key is pinned under the alias `geo-production`. Verify a replacement key independently before changing the pin.
Keep all three deployments on the same VPS with access to the same lock file in `/var/lock`.

The runner builds the app and runs Django tests on disposable PostGIS. On the VPS, the previous image is tagged before rebuilding. Pending migrations trigger a database backup in the shared infrastructure backups directory. Failed readiness checks restore the previous image when available. Keep migrations backward compatible. Review schema recovery separately and never restore a dump over new writes without a recovery plan.

An HTTP error fails readiness. GeoTrak must serve the homepage and login, while GeoLayers must redirect to its own login page and serve it successfully. Review the Actions log for the revision and probe results.

### Required GitHub Actions secrets

Repo **Settings to Secrets and variables to Actions**:

| Secret | Meaning |
| --- | --- |
| `DEPLOY_HOST` | VPS hostname or IP |
| `DEPLOY_USER` | SSH user |
| `DEPLOY_SSH_KEY` | Private key (full PEM) that can SSH as that user |
| `DEPLOY_PATH` | Absolute path to this repo clone on the VPS |
| `DEPLOY_SSH_PORT` | Optional; defaults to `22` if unset |

The VPS clone must be able to `git fetch origin main` non-interactively (deploy key or credential helper). Shared infra (`geo_infra`) and GeoTrak Maps (`naqel-mapserver` / VPS `geotrak-maps`) have their own Deploy workflows.
