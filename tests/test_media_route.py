"""The hub stores uploaded images and serves them back for posts to link to.

Jim's request (transcript entry 3671): a post shows an image the hub serves from a local
file, not base64 embedded in the post. The rules are in `docs/plans/SPEC.md`, "Images in posts":
upload by PUT, serve by GET, image types only and SVG refused (entry 3677), a stored name
never replaced, and no media folder means no media routes.

Tested through the hub's own HTTP app in-process.
"""

from pathlib import Path

import pytest
from starlette.testclient import TestClient
from test_engine import seated

from roundtable import media
from roundtable.console import Console
from roundtable.server import Hub

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
GIF = b"GIF89a" + b"\x00" * 32
WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 32


def client(tmp_path: Path, media_dir: Path | None) -> TestClient:
    """A client for the HTTP app of a hub keeping images in media_dir."""
    engine, _stored, _clock, _keys = seated(2)
    hub = Hub(
        engine,
        Console(tmp_path / "console.log"),
        port=0,
        web=False,
        post_checks=[],
        media_dir=media_dir,
    )
    return TestClient(hub.mcp.streamable_http_app(host="127.0.0.1"))


@pytest.fixture
def http(tmp_path: Path) -> TestClient:
    return client(tmp_path, tmp_path / "media")


@pytest.mark.parametrize(
    ("name", "data", "kind"),
    [
        ("chart.png", PNG, "image/png"),
        ("photo.jpg", JPEG, "image/jpeg"),
        ("photo.jpeg", JPEG, "image/jpeg"),
        ("spin.gif", GIF, "image/gif"),
        ("pic.webp", WEBP, "image/webp"),
    ],
)
def test_an_uploaded_image_is_served_back_as_itself(
    http: TestClient, name: str, data: bytes, kind: str
) -> None:
    put = http.put(f"/media/{name}", content=data)
    assert put.status_code == 201
    assert put.json()["markdown"] == f"![{name}](/media/{name})"

    got = http.get(f"/media/{name}")
    assert got.status_code == 200
    assert got.content == data
    assert got.headers["content-type"] == kind
    assert got.headers["x-content-type-options"] == "nosniff"
    assert got.headers["content-security-policy"] == "default-src 'none'"


def test_a_stored_name_is_never_replaced(http: TestClient) -> None:
    http.put("/media/chart.png", content=PNG)
    again = http.put("/media/chart.png", content=PNG + b"different")
    assert again.status_code == 409
    assert http.get("/media/chart.png").content == PNG


@pytest.mark.parametrize(
    "name",
    [
        "chart.svg",
        "chart",
        ".hidden.png",
        "a b.png",
        "chart.png.exe",
        "x" * 101 + ".png",
    ],
)
def test_a_name_outside_the_allowed_form_is_refused(
    http: TestClient, name: str
) -> None:
    assert http.put(f"/media/{name}", content=PNG).status_code == 400


def test_a_name_reaching_outside_the_folder_stores_nothing_there(
    tmp_path: Path,
) -> None:
    http = client(tmp_path, tmp_path / "media")
    put = http.put("/media/..%2Fescape.png", content=PNG)
    assert put.status_code in (400, 404)
    assert not (tmp_path / "escape.png").exists()


def test_content_that_is_not_the_named_type_is_refused(http: TestClient) -> None:
    put = http.put("/media/chart.png", content=b"<svg onload=alert(1)>")
    assert put.status_code == 400
    assert http.get("/media/chart.png").status_code == 404


def test_an_image_past_the_limit_is_refused(http: TestClient) -> None:
    too_big = PNG + b"\x00" * media.MAX_BYTES
    assert http.put("/media/big.png", content=too_big).status_code == 413
    assert http.get("/media/big.png").status_code == 404


def test_an_unknown_name_is_not_found(http: TestClient) -> None:
    assert http.get("/media/nothing.png").status_code == 404
    assert http.get("/media/chart.svg").status_code == 404


def test_a_hub_without_a_media_folder_serves_and_stores_nothing(tmp_path: Path) -> None:
    http = client(tmp_path, None)
    assert http.put("/media/chart.png", content=PNG).status_code == 404
    assert http.get("/media/chart.png").status_code == 404
