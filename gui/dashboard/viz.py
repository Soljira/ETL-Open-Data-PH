"""
Visualization helpers for the "Visualize" page.

The warehouse stores everything in one long table (`observations`), but the
PSA / BetterGov sources encode *time* in different places:

  month_variable : variable_name is the month  ("Jan" … "Dec", "Ave")
  month_entity   : entity_name ends with " - <Month>" / " - Annual"
  month_period   : period column holds the month name ("January" …)
  quarter_period : period column holds "Quarter 1" … "Quarter 4"
  year           : only a year (period may be "Annual")
  none           : no time axis at all (snapshots, e.g. CPI weights)

This module detects which encoding a dataset uses and normalises every row to

    (entity_id, entity_label, level, measure, year, sub)

where `sub` is 1-12 (month), 1-4 (quarter) or 0 (whole-year / annual value).
All DB access goes through the Django ORM, so it works on PostgreSQL (prod)
and SQLite (tests).
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
from collections import defaultdict
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Max, Min, Q

from .models import Observation

logger = logging.getLogger(__name__)

CACHE_TTL = 300  # seconds
MAX_ENTITIES = 8

MONTH_ABBR = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_MONTHS = {m.lower(): i + 1 for i, m in enumerate(MONTH_ABBR)}
_MONTHS.update({
    "january": 1, "february": 2, "march": 3, "april": 4, "june": 6, "july": 7,
    "august": 8, "september": 9, "sept": 9, "october": 10, "november": 11,
    "december": 12,
})
_ANNUAL_WORDS = {"ave", "avg", "average", "annual", "year", "yearly"}
_QUARTER_RE = re.compile(r"^\s*(?:quarter|q)\s*([1-4])\s*$", re.I)
_SUFFIX_RE = re.compile(r"^(.*)\s-\s([A-Za-z]+)$")
_LEAD_DOTS = re.compile(r"(^|\s-\s)([.\u2026]+)")
_ID_RE = re.compile(r"^[\w.\-]{1,100}$")


class VizError(Exception):
    """User-facing problem (bad parameter, unknown dataset…)."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def valid_dataset_id(value: str) -> str:
    if not value or not _ID_RE.match(value):
        raise VizError("Invalid or missing dataset_id")
    return value


def clean_label(raw: str) -> str:
    """'..National Capital Region (NCR) - ....Eggs' -> 'National Capital Region (NCR) - Eggs'"""
    return _LEAD_DOTS.sub(r"\1", raw or "").strip()


def indent_level(raw: str) -> int:
    """Hierarchy depth encoded by leading dots (2 dots = 1 level)."""
    m = _LEAD_DOTS.search(raw or "")
    return (len(m.group(2)) // 2) if m else 0


def month_index(token) -> int | None:
    """1-12 for a month name, 0 for 'Ave'/'Annual', None if not a month."""
    if token is None:
        return None
    t = str(token).strip().lower()
    if t in _ANNUAL_WORDS:
        return 0
    return _MONTHS.get(t)


def quarter_index(token) -> int | None:
    m = _QUARTER_RE.match(str(token or ""))
    return int(m.group(1)) if m else None


def _finite(v) -> bool:
    return v is not None and isinstance(v, (int, float)) and math.isfinite(v)


def period_label(gran: str, year, sub) -> str:
    if year is None:
        return "—"
    if sub == 0 or gran in ("year", "none"):
        return str(year)
    if gran == "month":
        return f"{year}-{sub:02d}"
    if gran == "quarter":
        return f"{year} Q{sub}"
    return str(year)


def _qs(dataset_id: str):
    # order_by() clears Meta.ordering (-id) so DISTINCT / GROUP BY behave.
    return Observation.objects.filter(dataset_id=dataset_id).order_by()


# ---------------------------------------------------------------------------
# dataset shape detection
# ---------------------------------------------------------------------------

def dataset_meta(dataset_id: str) -> dict:
    """Detect how the dataset encodes time and what its measures are (cached)."""
    valid_dataset_id(dataset_id)
    key = f"viz:meta:{dataset_id}"
    hit = cache.get(key)
    if hit:
        return hit

    qs = _qs(dataset_id)
    agg = qs.aggregate(rows=Count("id"), y0=Min("year"), y1=Max("year"))
    if not agg["rows"]:
        raise VizError(f"Unknown dataset '{dataset_id}'")

    variables = list(qs.values_list("variable_name", flat=True).distinct()[:500])
    periods = list(qs.exclude(period__isnull=True).values_list("period", flat=True).distinct()[:60])
    sample_entities = list(qs.values_list("entity_name", flat=True)[:400])
    has_year = agg["y0"] is not None

    month_vars = sum(1 for v in variables if month_index(v) not in (None, 0))
    suffixes = []
    for e in sample_entities:
        m = _SUFFIX_RE.match(e)
        if m and month_index(m.group(2)) is not None:
            suffixes.append(m.group(2))
    month_periods = sum(1 for p in periods if month_index(p) not in (None, 0))
    quarter_periods = sum(1 for p in periods if quarter_index(p))

    if month_vars >= 6:
        gran, time_src = "month", "variable"
    elif sample_entities and len(suffixes) / len(sample_entities) >= 0.5:
        gran, time_src = "month", "entity"
    elif month_periods >= 3:
        gran, time_src = "month", "period"
    elif quarter_periods >= 2:
        gran, time_src = "quarter", "period"
    elif has_year:
        gran, time_src = "year", None
    else:
        gran, time_src = "none", None

    if time_src == "variable":
        measures = ["Value"]
    else:
        measures = sorted(set(variables))

    years = sorted(
        y for y in qs.exclude(year__isnull=True).values_list("year", flat=True).distinct()
    )
    meta = {
        "dataset_id": dataset_id,
        "rows": agg["rows"],
        "gran": gran,
        "time_src": time_src,
        "measures": measures[:500],
        "years": years,
        "year_min": years[0] if years else None,
        "year_max": years[-1] if years else None,
        "suffix0": suffixes[0] if suffixes else None,
    }
    cache.set(key, meta, CACHE_TTL)
    return meta


def _parse_row(meta: dict, entity_name: str, variable: str, year, period):
    """-> (entity_id, measure, year, sub) or None when the row is unusable."""
    ts = meta["time_src"]
    yr = int(year) if year is not None else None

    if ts == "variable":
        sub = month_index(variable)
        if sub is None:
            return None
        return entity_name, "Value", yr, sub
    if ts == "entity":
        m = _SUFFIX_RE.match(entity_name)
        sub = month_index(m.group(2)) if m else None
        if sub is not None:
            return m.group(1), variable, yr, sub
        # Official annual figure is stored as a bare entity with period "Annual"
        if month_index(period) == 0:
            return entity_name, variable, yr, 0
        return None
    if ts == "period":
        sub = month_index(period) if meta["gran"] == "month" else (
            0 if month_index(period) == 0 else quarter_index(period))
        if sub is None:
            return None
        return entity_name, variable, yr, sub
    # plain yearly / snapshot data
    return entity_name, variable, yr, 0


def _row_filter(meta: dict, entity_ids, measure):
    """DB-side pre-filter so we never pull the whole dataset into Python."""
    q = Q()
    if entity_ids:
        if meta["time_src"] == "entity":
            ent_q = Q(entity_name__in=entity_ids, period="Annual")
            for eid in entity_ids:
                ent_q |= Q(entity_name__startswith=f"{eid} - ")
            q &= ent_q
        else:
            q &= Q(entity_name__in=entity_ids)
    if measure and meta["time_src"] != "variable":
        q &= Q(variable_name=measure)
    return q


def _iter_rows(meta: dict, q: Q, year_from=None, year_to=None):
    qs = _qs(meta["dataset_id"]).filter(q).exclude(value__isnull=True)
    if year_from is not None:
        qs = qs.filter(year__gte=year_from)
    if year_to is not None:
        qs = qs.filter(year__lte=year_to)
    for ent, var, yr, per, val in qs.values_list(
            "entity_name", "variable_name", "year", "period", "value").iterator(chunk_size=5000):
        if not _finite(val):
            continue
        parsed = _parse_row(meta, ent, var, yr, per)
        if parsed:
            yield parsed + (float(val),)


# ---------------------------------------------------------------------------
# public API used by the views
# ---------------------------------------------------------------------------

def overview() -> dict:
    hit = cache.get("viz:overview")
    if hit:
        return hit
    base = Observation.objects.order_by()
    totals = base.aggregate(rows=Count("id"), y0=Min("year"), y1=Max("year"))
    datasets = base.values("dataset_id").distinct().count()
    by_cat = list(
        base.values("category").annotate(rows=Count("id"), datasets=Count("dataset_id", distinct=True))
        .order_by("-rows")
    )
    cov = defaultdict(lambda: defaultdict(int))
    for r in (base.exclude(year__isnull=True).values("year", "category").annotate(n=Count("id"))):
        cov[r["year"]][r["category"]] = r["n"]
    cats = [c["category"] for c in by_cat]
    years = sorted(cov)
    data = {
        "rows": totals["rows"], "datasets": datasets,
        "year_min": totals["y0"], "year_max": totals["y1"],
        "categories": [{"name": c["category"], "rows": c["rows"], "datasets": c["datasets"]} for c in by_cat],
        "coverage": {
            "years": years,
            "series": [{"category": c, "data": [cov[y].get(c, 0) for y in years]} for c in cats],
        },
    }
    cache.set("viz:overview", data, CACHE_TTL)
    return data


def _bettergov_titles() -> dict:
    """dataset_id -> (dataset_name, resource_name) from data/raw/bettergov/_metadata.json"""
    root = os.environ.get("DATA_ROOT", str(Path(settings.BASE_DIR).parent / "data"))
    path = Path(root) / "raw" / "bettergov" / "_metadata.json"
    out = {}
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return out
    for fname, info in meta.items():
        parts = fname.rsplit(".", 1)[0].split("__")
        if len(parts) >= 3:
            out[f"bettergov_{parts[1]}_{parts[2]}"] = (info.get("dataset_name"), info.get("resource_name"))
    return out


def catalog() -> list[dict]:
    """One entry per dataset with enough info for a friendly picker (cached)."""
    hit = cache.get("viz:catalog")
    if hit:
        return hit
    base = Observation.objects.order_by()
    rows = list(
        base.values("dataset_id", "category").annotate(
            rows=Count("id"), first_id=Min("id"), y0=Min("year"), y1=Max("year"),
            entities=Count("entity_name", distinct=True),
            variables=Count("variable_name", distinct=True),
        )
    )
    first = {
        o["id"]: o for o in Observation.objects.filter(id__in=[r["first_id"] for r in rows])
        .values("id", "entity_name", "variable_name")
    }
    titles = _bettergov_titles()
    out = []
    for r in sorted(rows, key=lambda r: (r["category"], r["dataset_id"])):
        f = first.get(r["first_id"], {})
        title = None
        if r["dataset_id"] in titles:
            ds, res = titles[r["dataset_id"]]
            title = res if (res and ds and res.lower() in ds.lower()) else " — ".join(x for x in (ds, res) if x)
        sample_src = f.get("variable_name") if month_index(f.get("variable_name")) is None else f.get("entity_name")
        sample = clean_label(_SUFFIX_RE.sub(r"\1", sample_src or "")) if sample_src else ""
        span = f"{r['y0']}–{r['y1']}" if r["y0"] is not None else "no time axis"
        out.append({
            "id": r["dataset_id"],
            "category": r["category"],
            "title": title or r["dataset_id"],
            "rows": r["rows"],
            "entities": r["entities"],
            "variables": r["variables"],
            "span": span,
            "sample": sample[:80],
        })
    cache.set("viz:catalog", out, CACHE_TTL)
    return out


def list_entities(dataset_id: str, q: str = "", measure: str | None = None, limit: int = 40) -> dict:
    meta = dataset_meta(dataset_id)
    qs = _qs(dataset_id)
    if meta["time_src"] == "entity" and meta["suffix0"]:
        qs = qs.filter(entity_name__endswith=f" - {meta['suffix0']}")
    if measure and meta["time_src"] != "variable":
        qs = qs.filter(variable_name=measure)
    if q:
        qs = qs.filter(entity_name__icontains=q)
    rows = list(qs.values("entity_name").annotate(first=Min("id")).order_by("first")[: limit + 1])
    truncated = len(rows) > limit
    out = []
    seen = set()
    for r in rows[:limit]:
        raw = r["entity_name"]
        if meta["time_src"] == "entity":
            m = _SUFFIX_RE.match(raw)
            raw = m.group(1) if m else raw
        if raw in seen:
            continue
        seen.add(raw)
        out.append({"id": raw, "label": clean_label(raw) or raw, "level": indent_level(raw)})
    return {"entities": out, "truncated": truncated}


def trend(dataset_id: str, entity_ids: list[str], measure: str | None,
          granularity: str = "native", year_from=None, year_to=None) -> dict:
    meta = dataset_meta(dataset_id)
    if meta["gran"] == "none":
        raise VizError("This dataset has no time axis — use the Ranking view.")
    if not entity_ids:
        raise VizError("Pick at least one series.")
    entity_ids = entity_ids[:MAX_ENTITIES]
    measure = measure or (meta["measures"][0] if meta["measures"] else None)

    q = _row_filter(meta, entity_ids, measure)
    # entity -> (year, sub) -> [values]
    acc: dict[str, dict[tuple, list]] = defaultdict(lambda: defaultdict(list))
    wanted = set(entity_ids)
    for eid, _m, yr, sub, val in _iter_rows(meta, q, year_from, year_to):
        if eid in wanted and yr is not None:
            acc[eid][(yr, sub)].append(val)

    native = meta["gran"] if (granularity != "year" and meta["gran"] in ("month", "quarter")) else "year"
    series_vals: dict[str, dict[tuple, float]] = {}
    for eid in entity_ids:
        pts: dict[tuple, float] = {}
        cells = acc.get(eid, {})
        if native == "year":
            by_year = defaultdict(dict)
            for (yr, sub), vals in cells.items():
                by_year[yr][sub] = sum(vals) / len(vals)
            for yr, subs in by_year.items():
                if 0 in subs:                     # official annual / "Ave" value wins
                    pts[(yr, 0)] = subs[0]
                else:
                    pts[(yr, 0)] = sum(subs.values()) / len(subs)
        else:
            for (yr, sub), vals in cells.items():
                if sub == 0:
                    continue
                pts[(yr, sub)] = sum(vals) / len(vals)
        series_vals[eid] = pts

    keys = sorted({k for pts in series_vals.values() for k in pts})
    labels = [period_label(native, y, s) for y, s in keys]
    series = [{
        "id": eid,
        "label": clean_label(eid) or eid,
        "data": [round(series_vals[eid][k], 6) if k in series_vals[eid] else None for k in keys],
    } for eid in entity_ids]
    return {"granularity": native, "labels": labels, "series": series,
            "measure": measure, "has_data": bool(keys)}


def ranking(dataset_id: str, measure: str | None, year=None, period="auto",
            limit: int = 15, order: str = "desc", level: int | None = None) -> dict:
    meta = dataset_meta(dataset_id)
    measure = measure or (meta["measures"][0] if meta["measures"] else None)
    q = _row_filter(meta, None, measure)

    if meta["gran"] != "none":
        if year is None:
            year = meta["year_max"]
        rows = [r for r in _iter_rows(meta, q, year, year)]
    else:
        rows = [r for r in _iter_rows(meta, q)]

    subs = sorted({r[3] for r in rows})
    if not subs:
        return {"year": year, "period": None, "periods": [], "items": [], "measure": measure,
                "granularity": meta["gran"]}
    if period in (None, "", "auto"):
        chosen = 0 if 0 in subs else subs[-1]
    else:
        try:
            chosen = int(period)
        except ValueError:
            raise VizError("Invalid period")
        if chosen not in subs:
            chosen = 0 if 0 in subs else subs[-1]

    agg: dict[str, list] = defaultdict(list)
    for eid, _m, _y, sub, val in rows:
        if sub == chosen:
            agg[eid].append(val)
    items = [{"id": e, "label": clean_label(e) or e, "level": indent_level(e),
              "value": round(sum(v) / len(v), 6)} for e, v in agg.items()]
    levels = sorted({i["level"] for i in items})
    if level is not None:
        items = [i for i in items if i["level"] == level]
    items.sort(key=lambda i: i["value"], reverse=(order != "asc"))
    gran = meta["gran"]
    return {
        "year": year,
        "period": chosen,
        "period_label": period_label(gran, year, chosen) if gran != "none" else "snapshot",
        "periods": [{"value": s, "label": ("Annual / average" if s == 0 else
                                           (MONTH_ABBR[s - 1] if gran == "month" else f"Q{s}"))}
                    for s in subs],
        "items": items[:limit],
        "total_items": len(items),
        "levels": levels,
        "measure": measure,
        "granularity": gran,
    }
