import csv
import tempfile
from pathlib import Path
from datetime import datetime
from django.test import TestCase
from django.urls import reverse
from optimizer.optimize_routes import haversine_miles, travel_minutes, _chunk_directions_urls, export_route_csv, Stop


class UtilsTestCase(TestCase):
    def test_haversine_miles(self):
        # London to Paris distance ~213 miles
        london = (51.5074, -0.1278)
        paris = (48.8566, 2.3522)
        dist = haversine_miles(london, paris)
        self.assertAlmostEqual(dist, 213, delta=5)

    def test_travel_minutes_speed_adjustment(self):
        # Short distance should be slower per your logic
        p1 = (51.5, -0.1)
        p2 = (51.6, -0.1)
        mins = travel_minutes(p1, p2)
        self.assertTrue(mins > 0)

    def test_chunk_directions_urls(self):
        points = [(51.5, -0.1), (51.6, -0.1), (51.7, -0.1)]
        urls = _chunk_directions_urls(points, chunk_size=2)
        self.assertEqual(len(urls), 2)
        self.assertTrue(urls[0].startswith("https://www.google.com/maps/dir/"))

    def test_export_route_csv(self):
        stops = [
                Stop(lat=51.5, lng=-0.1, window_from_min=480, window_to_min=1020, service_min=5),
                Stop(lat=51.6, lng=-0.1, window_from_min=480, window_to_min=1020, service_min=5),
        ]
        order_indices = [0, 1]

        with tempfile.TemporaryDirectory() as tmp_dir:
            export_path = Path(tmp_dir) / "route.csv"
            export_route_csv(export_path, stops, order_indices)
            self.assertTrue(export_path.exists())

            with export_path.open() as f:
                rows = list(csv.reader(f))
                self.assertGreater(len(rows), 1)  # header + stops


class OptimizeRouteViewTests(TestCase):
    def setUp(self):
        self.url = reverse("optimize-route")  # update with your URL name

    def test_missing_file_param(self):
        # Should default to DEFAULT_CSV or return error if missing
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)  # or 404 depending on DEFAULT_CSV
        self.assertIn("map_links", response.json())

    def test_nonexistent_csv(self):
        response = self.client.get(self.url, {"file": "nonexistent.csv"})
        self.assertEqual(response.status_code, 404)
        self.assertIn("error", response.json())

    def test_valid_csv(self):
        # Create a small valid CSV
        with tempfile.TemporaryDirectory() as tmp_dir:
            csv_path = Path(tmp_dir) / "test.csv"
            with csv_path.open("w", newline="") as f:
                writer = csv.writer(f)



                writer.writerow(["pickup_lat", "pickup_lng", "dropoff_lat", "dropoff_lng", "pickup_time_from", "pickup_time_to", "dropoff_time_from","dropoff_time_to"])
                writer.writerow([51.5, -0.1, 51.6, -0.1, "08:00:00", "10:00:00","08:00:00", "10:00:00"])

            response = self.client.get(self.url, {"file": str(csv_path)})
            self.assertEqual(response.status_code, 200)
            data = response.json()
            self.assertIn("map_links", data)
            self.assertIsInstance(data["map_links"], list)
