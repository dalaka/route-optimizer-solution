# Calculate Distances: Use the Haversine formula to calculate the distance between two geographic points (latitude and longitude). This will help in finding the nearest stop for each leg of the route.

# Estimate Travel Time: Calculate travel time dynamically based on distance, using a lower speed for short distances and a higher speed for longer distances. This ensures more accurate travel time estimates.

# Generate Google Maps Links: Create a Google Maps link that plots the optimized route on a map. Ensure that each stop in the route is unique to avoid duplicate waypoints.

# Optimize Route: Implement a point-to-point optimization by choosing the nearest unvisited location at each step. Organize pickups and drop-offs so that each route segment has a maximum number of stops, making the routes efficient and manageable.

# Load and Process Data: Load the data from a CSV file, preprocess it by setting default values where necessary, and convert it into a format suitable for optimization.

# Save and Export Results: Export each optimized route segment to a CSV file, including total distance, total duration, and a link to the Google Maps route. Return all Google Maps links for easy access.


from __future__ import annotations
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass
from pathlib import Path
import math
import csv

try:
    from ortools.constraint_solver import pywrapcp, routing_enums_pb2
    ORTOOLS_AVAILABLE = True
except Exception:
    ORTOOLS_AVAILABLE = False

EARTH_RADIUS_KM = 6371.0
MILES_PER_KM = 0.621371


def read_requests_csv(file_path: Path) -> List[dict]:
    """
    Reads CSV with columns:
    pickup_lat, pickup_lng, dropoff_lat, dropoff_lng, pickup_time_from, pickup_time_to, dropoff_time_from, dropoff_time_to

    Returns a list of dicts suitable for route optimization.
    """
    rows = []
    with file_path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                rows.append({
                    "pickup_lat": row["pickup_lat"],
                    "pickup_lng": row["pickup_lng"],
                    "dropoff_lat": row["dropoff_lat"],
                    "dropoff_lng": row["dropoff_lng"],
                    "pickup_time_from": row["pickup_time_from"],
                    "pickup_time_to": row["pickup_time_to"],
                    "dropoff_time_from": row["dropoff_time_from"],
                    "dropoff_time_to": row["dropoff_time_to"],
                })
            except (ValueError, KeyError) as e:
                raise ValueError(f"Invalid row: {row} ({e})")
    return rows

def haversine_miles(a: Tuple[float, float], b: Tuple[float, float]) -> float:

    """Read longitude and latitude and returns the distance in miles"""

    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    h = math.sin(dlat/2)**2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon/2)**2
    km = 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))
    return km * MILES_PER_KM

def estimate_speed_mph(distance_miles: float) -> float:

    """"""
    if distance_miles <= 1.0:
        return 8.0
    if distance_miles <= 5.0:
        return 12.0
    if distance_miles <= 20.0:
        return 18.0
    return 28.0

def travel_minutes(a: Tuple[float, float], b: Tuple[float, float]) -> int:
    miles = haversine_miles(a, b)
    mph = estimate_speed_mph(miles)
    hours = miles / max(mph, 1e-6)
    return int(round(hours * 60))

@dataclass
class Stop:
    lat: float
    lng: float
    window_from_min: int  # minutes since day start
    window_to_min: int
    service_min: int = 3  # small dwell time
    is_pickup: bool = False
    linked_stop_index: Optional[int] = None  # index of matching pickup/dropoff for precedence

@dataclass
class OrtoolsRoute:
    order_indices: List[int]  # indices into stops array in visit order
    total_minutes: int
    total_miles: float

def hhmm_to_minutes(hhmmss: str) -> int:
    hh, mm, ss = [int(x) for x in hhmmss.split(":")]
    return hh * 60 + mm

def build_ortools_stops(rows: List[Dict], service_date: datetime) -> List[Stop]:
    stops: List[Stop] = []
    pickup_indices = []

    for idx, r in enumerate(rows):
        if r.get("pickup_lat") and r.get("pickup_lng"):
            stops.append(Stop(
                lat=float(r["pickup_lat"]),
                lng=float(r["pickup_lng"]),
                window_from_min=hhmm_to_minutes(r.get("pickup_time_from", "08:00:00")),
                window_to_min=hhmm_to_minutes(r.get("pickup_time_to", "11:00:00")),
                service_min=3,
                is_pickup=True,
                linked_stop_index=None,
            ))
            pickup_indices.append(len(stops) - 1)
        if r.get("dropoff_lat") and r.get("dropoff_lng"):
            dropoff_idx = len(stops)
            stops.append(Stop(
                lat=float(r["dropoff_lat"]),
                lng=float(r["dropoff_lng"]),
                window_from_min=hhmm_to_minutes(r.get("dropoff_time_from", "10:00:00")),
                window_to_min=hhmm_to_minutes(r.get("dropoff_time_to", "20:30:00")),
                service_min=3,
                is_pickup=False,
                linked_stop_index=None,
            ))
            # Link dropoff to the corresponding pickup if possible
            if pickup_indices:
                # Assuming pickups and dropoffs align by order in input rows
                linked_pickup = pickup_indices.pop(0)
                stops[linked_pickup].linked_stop_index = dropoff_idx
                stops[dropoff_idx].linked_stop_index = linked_pickup

    return stops

def optimize_with_ortools(stops: List[Stop], max_route_minutes: int = 8*60, max_route_miles: float = 120.0) -> Optional[OrtoolsRoute]:
    if not ORTOOLS_AVAILABLE or len(stops) < 2:
        return None

    depot_index = min(range(len(stops)), key=lambda i: stops[i].window_from_min)

    base = min(s.window_from_min for s in stops)
    norm_from = [max(0, s.window_from_min - base) for s in stops]
    norm_to = [max(norm_from[i], stops[i].window_to_min - base) for i in range(len(stops))]

    coords = [(s.lat, s.lng) for s in stops]
    n = len(stops)

    time_matrix = [[0]*n for _ in range(n)]
    miles_matrix = [[0.0]*n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            time_matrix[i][j] = travel_minutes(coords[i], coords[j])
            miles_matrix[i][j] = haversine_miles(coords[i], coords[j])

    manager = pywrapcp.RoutingIndexManager(n, 1, [depot_index], [depot_index])
    routing = pywrapcp.RoutingModel(manager)

    def time_callback(from_index, to_index):
        i = manager.IndexToNode(from_index)
        j = manager.IndexToNode(to_index)
        service = stops[i].service_min if i != depot_index else 0
        return time_matrix[i][j] + service

    transit_cb_idx = routing.RegisterTransitCallback(time_callback)
    routing.SetArcCostEvaluatorOfAllVehicles(transit_cb_idx)

    # Add time dimension
    HORIZON = 24*60
    routing.AddDimension(
        transit_cb_idx,
        slack_max=180,
        capacity=HORIZON,
        fix_start_cumul_to_zero=True,
        name='Time',
    )
    time_dim = routing.GetDimensionOrDie('Time')

    for i in range(n):
        idx = manager.NodeToIndex(i)
        time_dim.CumulVar(idx).SetRange(norm_from[i], norm_to[i])

    start_idx = routing.Start(0)
    end_idx = routing.End(0)
    time_dim.CumulVar(start_idx).SetRange(0, max(0, norm_to[depot_index]))
    time_dim.CumulVar(end_idx).SetRange(0, HORIZON)

    routing.AddVariableMinimizedByFinalizer(time_dim.CumulVar(end_idx))

    # Add distance dimension for max 120 miles
    def distance_callback(from_index, to_index):
        i = manager.IndexToNode(from_index)
        j = manager.IndexToNode(to_index)
        return int(miles_matrix[i][j] * 1000)  # use meters scaled for precision

    dist_cb_idx = routing.RegisterTransitCallback(distance_callback)
    routing.AddDimension(
        dist_cb_idx,
        0,
        int(max_route_miles * 1000),  # max in meters scaled
        True,
        "Distance"
    )
    dist_dim = routing.GetDimensionOrDie("Distance")

    # Pickup-Delivery precedence constraints
    for i, stop in enumerate(stops):
        if stop.is_pickup and stop.linked_stop_index is not None:
            pickup_idx = manager.NodeToIndex(i)
            delivery_idx = manager.NodeToIndex(stop.linked_stop_index)
            routing.AddPickupAndDelivery(pickup_idx, delivery_idx)
            routing.solver().Add(
                routing.VehicleVar(pickup_idx) == routing.VehicleVar(delivery_idx)
            )
            routing.solver().Add(
                time_dim.CumulVar(pickup_idx) <= time_dim.CumulVar(delivery_idx)
            )

    # Search parameters
    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    params.time_limit.seconds = 20

    solution = routing.SolveWithParameters(params)
    if not solution:
        return None

    index = routing.Start(0)
    order: List[int] = []
    total_minutes = 0
    total_miles = 0.0
    while not routing.IsEnd(index):
        node = manager.IndexToNode(index)
        order.append(node)
        next_index = solution.Value(routing.NextVar(index))
        if not routing.IsEnd(next_index):
            i = node
            j = manager.IndexToNode(next_index)
            total_minutes += time_matrix[i][j] + (stops[i].service_min if i != depot_index else 0)
            total_miles += miles_matrix[i][j]
        index = next_index

    return OrtoolsRoute(order_indices=order, total_minutes=total_minutes, total_miles=total_miles)

def export_route_csv(export_path: Path, stops: List[Stop], order_indices: List[int]) -> None:
    export_path.parent.mkdir(parents=True, exist_ok=True)

    # Remove duplicates while preserving order
    seen = set()
    unique_order_indices = []
    for idx in order_indices:
        if idx not in seen:
            seen.add(idx)
            unique_order_indices.append(idx)

    depot_start = stops[unique_order_indices[0]].window_from_min  # minutes from midnight

    with export_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "lat", "lng", "cumulative_time_min", "cumulative_distance_miles", "estimated_dropoff_time"
        ])

        cumulative_time = 0
        cumulative_distance = 0.0

        for i, idx in enumerate(unique_order_indices):
            stop = stops[idx]

            if i > 0:
                prev_idx = unique_order_indices[i - 1]
                dist = haversine_miles((stops[prev_idx].lat, stops[prev_idx].lng),
                                       (stop.lat, stop.lng))
                cumulative_distance += dist
                travel_time = travel_minutes((stops[prev_idx].lat, stops[prev_idx].lng),
                                             (stop.lat, stop.lng))
                service_time = stops[prev_idx].service_min if prev_idx != unique_order_indices[0] else 0
                cumulative_time += travel_time + service_time
            else:
                cumulative_time = 0
                cumulative_distance = 0.0

            est_time_min = depot_start + cumulative_time
            hours = est_time_min // 60
            minutes = est_time_min % 60
            est_time_str = f"{hours:02d}:{minutes:02d}"

            writer.writerow([
                stop.lat,
                stop.lng,
                cumulative_time,
                round(cumulative_distance, 2),
                est_time_str,
            ])


def _chunk_directions_urls(points: List[Tuple[float, float]], chunk_size=8) -> List[str]:
    base_url = "https://www.google.com/maps/dir/"
    urls = []

    # Remove duplicates while preserving order
    seen = set()
    unique_points = []
    for p in points:
        if p not in seen:
            seen.add(p)
            unique_points.append(p)

    for i in range(0, len(unique_points), chunk_size):
        chunk = unique_points[i:i+chunk_size]
        parts = [f"{lat},{lng}" for lat, lng in chunk]
        urls.append(base_url + "/".join(parts))

    return urls