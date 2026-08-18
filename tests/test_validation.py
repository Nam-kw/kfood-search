import pytest

from scraper.validation import ValidationError, validate_saved_shop


def _payload(*, price, price_status, compare_at_price=None, source_image_url=None):
    return {
        "meta": {"shop": "test"},
        "products": [
            {
                "source_product_id": "1",
                "source_variant_id": None,
                "price": price,
                "price_status": price_status,
                "compare_at_price": compare_at_price,
                "source_image_url": source_image_url,
            }
        ],
    }


@pytest.mark.parametrize(
    ("price", "price_status"),
    [
        (10.0, "valid"),
        (None, "explicit_free_promotion"),
        (None, "missing"),
    ],
)
def test_saved_price_contract_accepts_valid_combinations(price, price_status) -> None:
    validate_saved_shop(_payload(price=price, price_status=price_status))


@pytest.mark.parametrize(
    ("price", "price_status"),
    [
        (None, "valid"),
        (0, "valid"),
        (True, "valid"),
        (10.0, "missing"),
        (None, "unknown"),
    ],
)
def test_saved_price_contract_rejects_invalid_combinations(price, price_status) -> None:
    with pytest.raises(ValidationError):
        validate_saved_shop(_payload(price=price, price_status=price_status))


def test_saved_image_url_contract_rejects_non_http_urls() -> None:
    with pytest.raises(ValidationError, match="invalid source image URL"):
        validate_saved_shop(
            _payload(price=10.0, price_status="valid", source_image_url="file:///tmp/x.jpg")
        )
