import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from product.ai.order_extraction import mock_extract_order


PRODUCTS = [
    {"id": 1, "name": "Jamdani saree", "price": "2500.00", "stock": 100},
    {"id": 2, "name": "Jute tote bag", "price": "650.00", "stock": 100},
    {"id": 3, "name": "Nakshi kantha", "price": "1800.00", "stock": 100},
    {"id": 4, "name": "Ceramic mug", "price": "350.00", "stock": 100},
    {"id": 5, "name": "Block print kurti", "price": "1450.00", "stock": 100},
    {"id": 6, "name": "Handmade candle", "price": "500.00", "stock": 100},
    {"id": 7, "name": "Bamboo basket", "price": "750.00", "stock": 100},
    {"id": 8, "name": "Pearl earrings", "price": "800.00", "stock": 100},
]


class Command(BaseCommand):
    help = "Evaluate the offline Banglish order extractor against synthetic sample messages."

    def handle(self, *args, **options):
        samples_path = Path(__file__).resolve().parents[2] / "ai" / "eval" / "banglish_samples.jsonl"
        try:
            samples = [
                json.loads(line)
                for line in samples_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
        except (OSError, json.JSONDecodeError) as exc:
            raise CommandError(f"Unable to read extraction samples: {exc}") from exc
        if not samples:
            raise CommandError("No extraction samples were found.")

        product_names = {product["id"]: product["name"] for product in PRODUCTS}
        passed = 0
        for index, sample in enumerate(samples, start=1):
            result = mock_extract_order(sample["message"], PRODUCTS)
            actual = sorted(
                (product_names[item["product_id"]], item["quantity"])
                for item in result["items"]
            )
            expected = sorted(
                (item["product"], item["quantity"])
                for item in sample.get("expected_items", [])
            )
            unmatched_ok = (
                not sample.get("expect_unmatched")
                or bool(result.get("unmatched_text"))
            )
            success = actual == expected and unmatched_ok
            passed += int(success)
            self.stdout.write(
                f"{'PASS' if success else 'FAIL'} sample {index:02d}"
                + ("" if success else f" expected={expected!r} actual={actual!r}")
            )

        score = passed / len(samples) * 100
        self.stdout.write(f"Overall: {passed}/{len(samples)} ({score:.1f}%).")
        self.stdout.write("Samples are synthetic and are not a substitute for real seller messages.")
        if score < 80:
            raise CommandError("Extraction evaluation is below the required 80% threshold.")
