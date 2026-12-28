"""Catalog intelligence repository functions."""

from ._shared import *

def upsert_catalog_part_intelligence(conn: sqlite3.Connection, payload: dict) -> int:
    source = _normalize_text(payload.get("source")) or "rockauto"
    vehicle_fingerprint = _normalize_text(payload.get("vehicle_fingerprint"))
    part_name = _normalize_text(payload.get("part_name"))
    part_number = _normalize_text(payload.get("aftermarket_part_number"))

    existing = conn.execute(
        """
        SELECT id FROM catalog_part_intelligence
        WHERE source = ?
          AND COALESCE(vehicle_fingerprint, '') = COALESCE(?, '')
          AND LOWER(COALESCE(part_name, '')) = LOWER(COALESCE(?, ''))
          AND COALESCE(aftermarket_part_number, '') = COALESCE(?, '')
        LIMIT 1
        """,
        (source, vehicle_fingerprint, part_name, part_number),
    ).fetchone()

    values = (
        payload.get("vehicle_id"),
        vehicle_fingerprint,
        payload.get("year"),
        _normalize_text(payload.get("make")),
        _normalize_text(payload.get("model")),
        part_name,
        _normalize_text(payload.get("category")),
        part_number,
        _normalize_text(payload.get("brand")),
        _to_optional_float(payload.get("new_price")),
        _normalize_text(payload.get("currency")),
        _normalize_text(payload.get("part_grade")),
        _normalize_text(payload.get("fitment_notes")),
        _normalize_text(payload.get("image_url")),
        _normalize_text(payload.get("source_url")),
        _to_optional_float(payload.get("confidence")),
        _json_or_none(payload.get("raw_json")),
    )

    if existing is not None:
        conn.execute(
            """
            UPDATE catalog_part_intelligence
            SET vehicle_id = COALESCE(?, vehicle_id),
                vehicle_fingerprint = COALESCE(?, vehicle_fingerprint),
                year = COALESCE(?, year),
                make = COALESCE(?, make),
                model = COALESCE(?, model),
                part_name = COALESCE(?, part_name),
                category = COALESCE(?, category),
                aftermarket_part_number = COALESCE(?, aftermarket_part_number),
                brand = COALESCE(?, brand),
                new_price = COALESCE(?, new_price),
                currency = COALESCE(?, currency),
                part_grade = COALESCE(?, part_grade),
                fitment_notes = COALESCE(?, fitment_notes),
                image_url = COALESCE(?, image_url),
                source_url = COALESCE(?, source_url),
                confidence = COALESCE(?, confidence),
                raw_json = COALESCE(?, raw_json),
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (*values, existing["id"]),
        )
        return int(existing["id"])

    cur = conn.execute(
        """
        INSERT INTO catalog_part_intelligence (
            source, vehicle_id, vehicle_fingerprint, year, make, model,
            part_name, category, aftermarket_part_number, brand,
            new_price, currency, part_grade, fitment_notes, image_url, source_url, confidence, raw_json
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (source, *values),
    )
    new_id = cur.lastrowid
    assert new_id is not None
    return int(new_id)

def get_catalog_part_intelligence(
    conn: sqlite3.Connection,
    *,
    vehicle_id: int | None = None,
    vehicle_fingerprint: str | None = None,
    part_name: str | None = None,
    source: str | None = None,
    limit: int = 25,
) -> list[dict]:
    predicates: list[str] = []
    parameters: list[object] = []
    if vehicle_id is not None:
        predicates.append("vehicle_id = ?")
        parameters.append(vehicle_id)
    normalized_fingerprint = _normalize_text(vehicle_fingerprint)
    if normalized_fingerprint is not None:
        predicates.append("vehicle_fingerprint = ?")
        parameters.append(normalized_fingerprint)
    normalized_part = _normalize_text(part_name)
    if normalized_part is not None:
        predicates.append("LOWER(part_name) = LOWER(?)")
        parameters.append(normalized_part)
    normalized_source = _normalize_text(source)
    if normalized_source is not None:
        predicates.append("source = ?")
        parameters.append(normalized_source)

    where_clause = f"WHERE {' AND '.join(predicates)}" if predicates else ""
    rows = conn.execute(
        f"""
        SELECT * FROM catalog_part_intelligence
        {where_clause}
        ORDER BY COALESCE(confidence, 0) DESC, updated_at DESC, id DESC
        LIMIT ?
        """,
        (*parameters, _safe_limit(limit)),
    ).fetchall()
    return [dict(row) for row in rows]

def get_best_catalog_part_number(
    conn: sqlite3.Connection,
    *,
    vehicle_id: int | None = None,
    vehicle_fingerprint: str | None = None,
    part_name: str | None = None,
) -> str | None:
    rows = get_catalog_part_intelligence(
        conn,
        vehicle_id=vehicle_id,
        vehicle_fingerprint=vehicle_fingerprint,
        part_name=part_name,
        limit=10,
    )
    for row in rows:
        if _normalize_text(row.get("aftermarket_part_number")):
            return _normalize_text(row["aftermarket_part_number"])
    return None

__all__ = [
    'upsert_catalog_part_intelligence',
    'get_catalog_part_intelligence',
    'get_best_catalog_part_number'
]
