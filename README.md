# GeoLayers

GeoLayers is a web app for putting GIS data on a map without desktop software. Upload a shapefile or a KML/KMZ file, style it in the browser, combine layers into a map, and share the result with your team or through a public link.

It's a Django app on top of PostGIS. Layers are served as vector tiles by [Martin](https://github.com/maplibre/martin), and every tile request is checked against the user's access or the share link before it goes out.

## Features

- **Uploads:** zipped shapefiles, KML and KMZ, up to 200 MB by default. A KML file with mixed geometry is split into separate point, line and polygon layers and keeps its original colours.
- **Styling:** colours, line widths, opacity, labels and point icons, with a live preview. Colours and icons can also follow an attribute, such as road type or status.
- **Map builder:** stack layers over a Mapbox basemap, reorder them, switch labels and icons on or off, and click a feature to see its details. The legend is built from the layer styles.
- **Team sharing:** give other users view or edit access to a layer or a map.
- **Share links:** public links to a layer or a map. They can expire, be revoked at any time, and always show the current style. An optional edit key lets another app save display changes such as visibility and labels.
- **Accounts:** role-based permissions, login lockout, rate limits, and JWT access for API clients.

## Built with

| Part | Technology |
| --- | --- |
| Backend | Python 3.12, Django 5.2, Django REST Framework |
| Database | PostgreSQL with PostGIS |
| Imports | GDAL (`ogr2ogr`) |
| Tiles | Martin, behind Nginx |
| Frontend | Django templates, plain JavaScript, Mapbox GL JS |
| Shared map viewer | MapLibre GL JS |
| Deployment | Docker, GitHub Actions |

## How it works

1. An upload is validated, then imported by `ogr2ogr` into its own PostGIS table, `layers_data.layer_<id>`.
2. One SQL function, `geolayers_tile`, turns any of those tables into vector tiles, so new layers work without restarting Martin.
3. When a browser asks for a tile, Nginx first asks Django whether the request is allowed. If it is, Nginx fetches the tile from Martin.
4. A share link, `/s/<token>`, returns a MapLibre style document that is rebuilt on each request. That's why style changes show up in shared maps without creating a new link.

## Project structure

```
apps/
  accounts/   Users, roles, login and JWT
  layers/     Uploads, imports, styling and tile access
  maps/       Saved maps and their layers
  shares/     Share links and edit keys
  core/       Pages, error handling and shared helpers
config/       Django settings and URLs
templates/    HTML pages
static/       CSS, JavaScript and images
public/sdk/   Map script that displays share links
integration/  React wrapper for the map script and the integration guide (PDF)
sdk_tests/    Tests for the map script
scripts/      Release checks, deployment and map script release
```

## Getting started

You need Docker and a [Mapbox access token](https://docs.mapbox.com/help/getting-started/access-tokens/). PostGIS, Martin and Nginx run in a separate stack, `geo_infra`, which should sit next to this folder.

**1. Start the shared stack**

```bash
cd ../geo_infra
docker compose up -d
```

**2. Create a `.env` file in this folder**

```ini
DEBUG=True
SECRET_KEY=any-long-random-string
ALLOWED_HOSTS=localhost,127.0.0.1
DATABASE_URL=postgis://geolayers_user:<password>@postgis:5432/geolayers
TILE_AUTH_SHARED_SECRET=<secret>
MAPBOX_ACCESS_TOKEN=<token>
```

The database password and the tile secret must match `GEOLAYERS_DB_PASSWORD` and `GEOLAYERS_TILE_AUTH_SHARED_SECRET` in `geo_infra/.env`.

**3. Start the app**

```bash
docker compose up -d --build
```

Migrations run on startup. The first time only, restart Martin once they finish so it picks up the tile function:

```bash
cd ../geo_infra
docker compose restart martin
```

**4. Create the admin account**

Open <http://localhost:8081/onetime/>. This page only works while there are no users.

## Configuration

These are the settings you're most likely to change. The full list, with defaults, is in `config/settings.py`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `ALLOW_PUBLIC_SIGNUP` | `False` | Let anyone create an account at `/signup/` |
| `SHARE_PUBLIC_BASE_URL` | request host | Address used in copied share links |
| `SHARE_LINK_MAX_TTL_DAYS` | `365` | Longest expiry allowed for a share link. Links can also be set to never expire |
| `MAX_SHAPEFILE_UPLOAD_SIZE` | 200 MB | Upload limit, in bytes. Nginx has its own limit of 250 MB |
| `USE_TLS` | `False` | Turn on once the site runs on HTTPS. Enables secure cookies, HSTS and the HTTPS redirect |

With `DEBUG=False`, the app won't start without `TILE_AUTH_SHARED_SECRET`.

## API

The web pages use the same REST API that is open to other clients. Get a token from `POST /api/auth/token/` and send it as `Authorization: Bearer <token>`.

| Endpoint | Purpose |
| --- | --- |
| `/api/auth/` | Login, tokens, profile, users and roles |
| `/api/layers/` | Upload, style, share and delete layers |
| `/api/layer-groups/` | Manage all the layers from one KML/KMZ upload together |
| `/api/maps/` | Maps, their layers and layer order |
| `/api/share-links/` | Create and revoke share links and edit keys |

## Tests

```bash
bash scripts/verify.sh
```

This builds the image and runs the full test suite against a temporary PostGIS container. It's the same check that runs before each deployment. To test only the map script, with Node.js 22:

```bash
node --test sdk_tests/sdk.test.mjs
```

## Changing the map script

`public/sdk/next/` is the working copy and `public/sdk/v1/` is the released one. Edit only `next/`, and try it with a share link at `/sdk/next/demo.html`. When it's ready, release it and commit both folders:

```bash
python scripts/release_sdk.py
```

Other apps load `v1` directly, so don't rename or remove anything they might use. Breaking changes belong in a new `v2` folder.

## Deployment

Pushing doesn't deploy anything. To release, run the **Deploy to production** workflow from the Actions tab on `main`. It runs the tests, backs up the database if there are new migrations, starts the new version and checks that the site responds. If that fails, it goes back to the previous image. Migrations aren't rolled back, so keep them backward compatible.

The workflow needs these repository secrets: `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`, `DEPLOY_PATH`, and `DEPLOY_SSH_PORT` if SSH isn't on port 22. The server needs its own `.env` with production values, and its clone must be able to fetch from GitHub.
