from zorin_wallpaper_rotator.unsplash import _is_plus_url, _is_premium_photo


def test_is_plus_url_detects_plus_host() -> None:
    assert _is_plus_url("https://plus.unsplash.com/photo-123") is True
    assert _is_plus_url("https://images.unsplash.com/photo-123") is False


def test_is_premium_photo_by_flags() -> None:
    assert _is_premium_photo({"plus": True, "urls": {}}) is True
    assert _is_premium_photo({"premium": True, "urls": {}}) is True


def test_is_premium_photo_by_url_host() -> None:
    photo = {
        "plus": False,
        "premium": False,
        "urls": {"raw": "https://plus.unsplash.com/premium_photo-abc"},
    }
    assert _is_premium_photo(photo) is True


def test_is_premium_photo_false_for_standard_image() -> None:
    photo = {
        "plus": False,
        "premium": False,
        "urls": {"raw": "https://images.unsplash.com/photo-abc"},
    }
    assert _is_premium_photo(photo) is False
