from __future__ import annotations
from pathlib import Path
from datetime import datetime
from typing import List, Tuple
from django.http import JsonResponse, HttpRequest, HttpResponse
from django.conf import settings
from django.shortcuts import render
import csv
from .optimize_routes import (
    build_ortools_stops,
    optimize_with_ortools,
    export_route_csv,
    _chunk_directions_urls,
    read_requests_csv,
    ORTOOLS_AVAILABLE,
)
DATA_DIR = Path(settings.BASE_DIR) / "data"
DEFAULT_CSV = DATA_DIR / "customer-requests-testingLondon36.csv"
EXPORTS_DIR = DATA_DIR / "exports"




def optimize_route_view(request: HttpRequest) -> JsonResponse:


    rel = request.GET.get("file")
    if rel:
        print('yes')
        # Accept absolute paths for testing, relative for production
        path_candidate = Path(rel)
        if path_candidate.is_absolute():
            csv_path = path_candidate
        else:
            csv_path = DATA_DIR / rel
    else:
        csv_path = DEFAULT_CSV

    try:
        rows = read_requests_csv(csv_path)
    except FileNotFoundError:
        return JsonResponse({"error": f"CSV not found: {csv_path}"}, status=404)

    ort_stops = build_ortools_stops(rows, service_date=datetime.now())

    if not ORTOOLS_AVAILABLE:
        return JsonResponse({
            "error": "OR-Tools not installed",
            "hint": "Add 'ortools>=9.10' to requirements.txt and pip install",
        }, status=501)

    route = optimize_with_ortools(ort_stops)
    if not route or not route.order_indices:
        return JsonResponse({"error": "No route found."}, status=404)

    # Export CSV with detailed info
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    export_path = EXPORTS_DIR / f"route_{timestamp}_ortools.csv"
    export_route_csv(export_path, ort_stops, route.order_indices)

    # Build ordered points list for Google Maps
    ordered_points = [(ort_stops[i].lat, ort_stops[i].lng) for i in route.order_indices]

    # Build chunked Google Maps links
    map_links = _chunk_directions_urls(ordered_points)

    return JsonResponse({"map_links": map_links})

def data_source_view(request: HttpRequest) -> HttpResponse:
    """Renders the raw CSV as an HTML table.
    Override the file via ?file=your-file.csv (relative to the data/ folder).
    """
    rel = request.GET.get("file")
    csv_path = (DATA_DIR / rel) if rel else DEFAULT_CSV

    try:
        rows = read_requests_csv(csv_path)
    except FileNotFoundError:
        return HttpResponse(f"CSV not found: {csv_path.name}", status=404)

    return render(request, "optimizer/data_source.html", {"rows": rows})