"""
Views for the Visualize page.

  GET /visualize/                      -> the page itself
  GET /visualize/api/overview          -> totals + per-category + per-year coverage
  GET /visualize/api/catalog           -> every dataset (id, title, span, sample)
  GET /visualize/api/meta              -> ?dataset_id=            time encoding + measures + years
  GET /visualize/api/entities          -> ?dataset_id=&q=&measure=&limit=
  GET /visualize/api/trend             -> ?dataset_id=&measure=&entity=..&entity=..&granularity=&year_from=&year_to=
  GET /visualize/api/ranking           -> ?dataset_id=&measure=&year=&period=&limit=&order=

All data endpoints return JSON; problems come back as {"error": "..."} with a
4xx/5xx status so the front-end can show a friendly message.
"""
import logging

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from . import viz

logger = logging.getLogger(__name__)


def _int(request, name, default=None, lo=None, hi=None):
    raw = request.GET.get(name, "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
    except ValueError:
        raise viz.VizError(f"'{name}' must be a whole number")
    if lo is not None:
        val = max(lo, val)
    if hi is not None:
        val = min(hi, val)
    return val


def _json(fn):
    """Wrap a data view: friendly errors instead of stack traces."""
    def inner(request, *args, **kwargs):
        try:
            return JsonResponse(fn(request, *args, **kwargs))
        except viz.VizError as exc:
            return JsonResponse({"error": str(exc)}, status=400)
        except Exception as exc:  # DB down, table missing, …
            logger.exception("visualize api failed")
            return JsonResponse(
                {"error": "Could not read the data warehouse. Has the pipeline loaded data yet?",
                 "detail": str(exc)[:200]},
                status=500,
            )
    inner.__name__ = fn.__name__
    return require_GET(inner)


@require_GET
def visualize(request):
    return render(request, "visualize.html")


@_json
def api_overview(request):
    return viz.overview()


@_json
def api_catalog(request):
    return {"datasets": viz.catalog()}


@_json
def api_meta(request):
    return viz.dataset_meta(viz.valid_dataset_id(request.GET.get("dataset_id", "")))


@_json
def api_entities(request):
    ds = viz.valid_dataset_id(request.GET.get("dataset_id", ""))
    return viz.list_entities(
        ds,
        q=request.GET.get("q", "").strip()[:80],
        measure=request.GET.get("measure") or None,
        limit=_int(request, "limit", 40, 1, 100),
    )


@_json
def api_trend(request):
    ds = viz.valid_dataset_id(request.GET.get("dataset_id", ""))
    return viz.trend(
        ds,
        entity_ids=[e for e in request.GET.getlist("entity") if e],
        measure=request.GET.get("measure") or None,
        granularity=request.GET.get("granularity", "native"),
        year_from=_int(request, "year_from"),
        year_to=_int(request, "year_to"),
    )


@_json
def api_ranking(request):
    ds = viz.valid_dataset_id(request.GET.get("dataset_id", ""))
    return viz.ranking(
        ds,
        measure=request.GET.get("measure") or None,
        year=_int(request, "year"),
        period=request.GET.get("period", "auto"),
        limit=_int(request, "limit", 15, 3, 50),
        order="asc" if request.GET.get("order") == "asc" else "desc",
        level=_int(request, "level", None, 0, 20),
    )
