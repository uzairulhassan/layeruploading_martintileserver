"""Shared PostGIS import helpers for shapefile and KML/KMZ uploads.

Shapefile (.zip with .shp/.shx/.dbf/.prj) import lives here. KML/KMZ splitting
lives in ``kml_import`` and reuses these helpers (ogr2ogr runner, table naming,
introspection, table drop). Layer row deletes drop tables via the ``LayerInfo``
``pre_delete`` signal (see ``signals``). Every imported table sits in
``LAYER_TABLE_SCHEMA`` (default ``layers_data``) and is served by Martin via
``layers_data.geolayers_tile(?layer=<table>)`` with no catalog reload.
"""
import logging
import shutil
import subprocess
import tempfile
import uuid
import zipfile
from pathlib import Path

from django.conf import settings
from django.db import connection, transaction

from apps.core.api_errors import ErrorCode, PublicError

from .models import LayerGroup, LayerInfo

logger = logging.getLogger(__name__)

REQUIRED_SHAPEFILE_EXTENSIONS = {".shp", ".shx", ".dbf"}

_GEOMETRY_TYPE_MAP = {
    "POINT": LayerInfo.GeometryType.POINT,
    "MULTIPOINT": LayerInfo.GeometryType.MULTIPOINT,
    "LINESTRING": LayerInfo.GeometryType.LINESTRING,
    "MULTILINESTRING": LayerInfo.GeometryType.MULTILINESTRING,
    "POLYGON": LayerInfo.GeometryType.POLYGON,
    "MULTIPOLYGON": LayerInfo.GeometryType.MULTIPOLYGON,
}

# Safe client copy when GDAL/ogr2ogr fails. Never include stderr or install paths.
LAYER_IMPORT_FAILED_MESSAGE = (
    "We could not import this file. Check the format and try again."
)
LAYER_IMPORT_TOOLS_UNAVAILABLE_MESSAGE = (
    "Map import tools aren't available right now. Try again later."
)


class LayerImportError(PublicError):
    """User-correctable import failure (shapefile / KML). Message must be client-safe."""

    default_code = ErrorCode.LAYER_IMPORT_FAILED


def _pg_connection_string() -> str:
    db = settings.DATABASES["default"]
    parts = [
        f"dbname='{db['NAME']}'",
        f"host='{db.get('HOST') or 'localhost'}'",
        f"port='{db.get('PORT') or 5432}'",
        f"user='{db['USER']}'",
        f"password='{db['PASSWORD']}'",
    ]
    return "PG:" + " ".join(parts)


def _safe_zip_member_name(name: str) -> str:
    """Return a flat basename for a zip entry, or raise if the path looks hostile."""
    normalized = name.replace("\\", "/")
    if not normalized or normalized.endswith("/"):
        raise LayerImportError("This ZIP file contains an unsafe file path, so it can't be used.")
    if normalized.startswith("/") or normalized.startswith("../") or "/../" in f"/{normalized}/":
        raise LayerImportError("This ZIP file contains an unsafe file path, so it can't be used.")
    basename = Path(normalized).name
    if not basename or basename in {".", ".."}:
        raise LayerImportError("This ZIP file contains an unsafe file path, so it can't be used.")
    return basename


def _extract_shapefile(zip_path: Path, dest_dir: Path) -> Path:
    """Extract shapefile sidecars into ``dest_dir`` using basenames only (no zip-slip)."""
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            # Basename-only write: archive paths cannot escape ``dest_dir``.
            target = dest_dir / _safe_zip_member_name(info.filename)
            with zf.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)

    shp_files = list(dest_dir.glob("*.shp"))
    if not shp_files:
        raise LayerImportError("The ZIP file has no .shp file in it.")
    if len(shp_files) > 1:
        raise LayerImportError("The ZIP file should contain exactly one shapefile.")

    shp_path = shp_files[0]
    stem = shp_path.stem
    present = {p.suffix.lower() for p in dest_dir.glob(f"{stem}.*")}
    missing = REQUIRED_SHAPEFILE_EXTENSIONS - present
    if missing:
        raise LayerImportError(f"The shapefile is missing: {', '.join(sorted(missing))}")
    return shp_path


def _generate_table_name() -> str:
    return f"layer_{uuid.uuid4().hex}"


def _ensure_schema_exists(schema_name: str):
    """Ensure the layer schema exists and new tables are readable by Martin."""
    with connection.cursor() as cursor:
        cursor.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema_name}"')
        cursor.execute(f'GRANT USAGE ON SCHEMA "{schema_name}" TO martin_reader')
        # Applies to tables this role creates later (ogr2ogr / KML import).
        cursor.execute(
            f'ALTER DEFAULT PRIVILEGES IN SCHEMA "{schema_name}" '
            f"GRANT SELECT ON TABLES TO martin_reader"
        )


def _grant_martin_read(schema_name: str, table_name: str):
    """Martin serves tiles as ``martin_reader`` via SECURITY INVOKER geolayers_tile."""
    with connection.cursor() as cursor:
        cursor.execute(f'GRANT SELECT ON "{schema_name}"."{table_name}" TO martin_reader')


def _ensure_spatial_index(schema_name: str, table_name: str):
    """GIST index speeds Martin tile queries on large layers."""
    index_name = f"{table_name}_geom_idx"
    with connection.cursor() as cursor:
        cursor.execute(
            f'CREATE INDEX IF NOT EXISTS "{index_name}" '
            f'ON "{schema_name}"."{table_name}" USING GIST (geom)'
        )
        cursor.execute(f'ANALYZE "{schema_name}"."{table_name}"')
    _grant_martin_read(schema_name, table_name)


def _run_ogr2ogr(shp_path: Path, schema_name: str, table_name: str):
    cmd = [
        settings.OGR2OGR_PATH,
        "-f", "PostgreSQL",
        _pg_connection_string(),
        str(shp_path),
        "-nln", f"{schema_name}.{table_name}",
        "-lco", "GEOMETRY_NAME=geom",
        "-lco", "FID=id",
        "-lco", "PRECISION=NO",
        "-t_srs", "EPSG:4326",
        "-nlt", "PROMOTE_TO_MULTI",
        "-overwrite",
    ]
    run_ogr2ogr(cmd)


def run_ogr2ogr(cmd: list[str]):
    """Run one ogr2ogr command; failures become a safe ``LayerImportError``.

    Full ogr2ogr stderr/stdout and install paths are logged server-side only and
    never returned to API clients.
    """
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except FileNotFoundError as exc:
        logger.error(
            "ogr2ogr executable not found at %s: %s",
            settings.OGR2OGR_PATH,
            exc,
        )
        raise LayerImportError(LAYER_IMPORT_TOOLS_UNAVAILABLE_MESSAGE) from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        logger.error(
            "ogr2ogr failed (exit %s): %s",
            result.returncode,
            detail or "(no output)",
        )
        raise LayerImportError(LAYER_IMPORT_FAILED_MESSAGE)


def _introspect_table(schema_name: str, table_name: str) -> dict:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT type, srid FROM geometry_columns WHERE f_table_schema = %s AND f_table_name = %s",
            [schema_name, table_name],
        )
        row = cursor.fetchone()
        raw_geometry_type, srid = (row[0], row[1]) if row else ("GEOMETRY", 4326)

        cursor.execute(f'SELECT COUNT(*) FROM "{schema_name}"."{table_name}"')
        feature_count = cursor.fetchone()[0]

        bounds = None
        if feature_count:
            cursor.execute(
                f'SELECT ST_XMin(e), ST_YMin(e), ST_XMax(e), ST_YMax(e) '
                f'FROM (SELECT ST_Extent(geom) AS e FROM "{schema_name}"."{table_name}") s'
            )
            extent_row = cursor.fetchone()
            if extent_row and extent_row[0] is not None:
                bounds = [round(v, 6) for v in extent_row]

        cursor.execute(
            """
            SELECT column_name, data_type FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
              AND column_name NOT IN ('id', 'geom')
            ORDER BY ordinal_position
            """,
            [schema_name, table_name],
        )
        attribute_schema = [{"name": r[0], "type": r[1]} for r in cursor.fetchall()]

    return {
        "geometry_type": _GEOMETRY_TYPE_MAP.get((raw_geometry_type or "").upper(), LayerInfo.GeometryType.GEOMETRY),
        "srid": srid or 4326,
        "feature_count": feature_count,
        "bounds": bounds,
        "attribute_schema": attribute_schema,
    }


def drop_layer_table(schema_name: str, table_name: str):
    """Drop a PostGIS layer (or staging) table if it exists."""
    with connection.cursor() as cursor:
        cursor.execute(f'DROP TABLE IF EXISTS "{schema_name}"."{table_name}" CASCADE')


def import_shapefile(*, owner, name: str, description: str, uploaded_file) -> LayerInfo:
    """Extracts an uploaded .zip shapefile and imports it into a new PostGIS table."""
    schema_name = settings.LAYER_TABLE_SCHEMA
    table_name = _generate_table_name()

    with tempfile.TemporaryDirectory(prefix="shp_upload_") as tmp:
        tmp_dir = Path(tmp)
        zip_path = tmp_dir / "upload.zip"
        with open(zip_path, "wb") as fh:
            for chunk in uploaded_file.chunks():
                fh.write(chunk)

        extract_dir = tmp_dir / "extracted"
        extract_dir.mkdir()
        shp_path = _extract_shapefile(zip_path, extract_dir)

        _ensure_schema_exists(schema_name)
        _run_ogr2ogr(shp_path, schema_name, table_name)
        _ensure_spatial_index(schema_name, table_name)

    try:
        metadata = _introspect_table(schema_name, table_name)
        with transaction.atomic():
            layer = LayerInfo.objects.create(
                owner=owner,
                name=name,
                description=description,
                schema_name=schema_name,
                table_name=table_name,
                source_filename=getattr(uploaded_file, "name", ""),
                style={},
                **metadata,
            )
    except Exception:
        drop_layer_table(schema_name, table_name)
        raise

    return layer


def delete_layer(layer: LayerInfo):
    """Delete the layer row (signal drops its table). Empty KML groups go too."""
    group_id = layer.group_id
    with transaction.atomic():
        layer.delete()
        if group_id and not LayerInfo.objects.filter(group_id=group_id).exists():
            LayerGroup.objects.filter(pk=group_id).delete()


def delete_layer_group(group: LayerGroup):
    """Delete a KML/KMZ group; cascaded layers drop their tables via signal."""
    group.delete()


def distinct_attribute_values(layer: LayerInfo, field_name: str, *, limit: int = 40) -> list[str]:
    """Return distinct non-empty values for categorical styling (color/icon by attribute).

    ``field_name`` must be in ``attribute_schema``. Values are capped so the style
    UI stays usable for high-cardinality fields.
    """
    allowed = {col.get("name") for col in (layer.attribute_schema or []) if col.get("name")}
    if field_name not in allowed:
        raise PublicError(
            "Unknown attribute field.",
            code=ErrorCode.VALIDATION_ERROR,
        )

    limit = max(1, min(int(limit or 40), 80))
    with connection.cursor() as cursor:
        cursor.execute(
            f'''
            SELECT DISTINCT btrim("{field_name}"::text) AS value
            FROM "{layer.schema_name}"."{layer.table_name}"
            WHERE "{field_name}" IS NOT NULL
              AND btrim("{field_name}"::text) <> ''
            ORDER BY 1
            LIMIT %s
            ''',
            [limit],
        )
        rows = cursor.fetchall()
    values: list[str] = []
    for row in rows:
        text = str(row[0]).strip() if row and row[0] is not None else ""
        if text:
            values.append(text)
    return values
