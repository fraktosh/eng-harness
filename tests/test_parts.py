"""Parts: the DigiKey client (mocked), the source table, and library imports."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from eng_harness.cli.main import app
from eng_harness.errors import ConfigError, KicadError
from eng_harness.kicad import imports
from eng_harness.parts import SOURCES, Access, Credentials, DigiKeyClient, PartsError, fetchable

TOKEN = {"access_token": "token-abc", "expires_in": 600, "token_type": "Bearer"}
SEARCH = {
    "Products": [
        {
            "ManufacturerProductNumber": "LM358DR",
            "Manufacturer": {"Name": "Texas Instruments"},
            "Description": {"ProductDescription": "IC OPAMP GP 2 CIRCUIT 8SOIC"},
            "ProductStatus": "Active",
            "DatasheetUrl": "https://example.test/lm358.pdf",
            "QuantityAvailable": 12345,
            "StandardPricing": [
                {"BreakQuantity": 10, "UnitPrice": 0.45},
                {"BreakQuantity": 1, "UnitPrice": 0.62},
                {"BreakQuantity": 100, "UnitPrice": 0.31},
            ],
        },
        {"Description": {"ProductDescription": "no part number, ignored"}},
    ]
}

SYMBOL_LIB = """(kicad_symbol_lib (version 20231120)
  (symbol "LM358" (pin_names (offset 0.127))
    (symbol "LM358_0_1" (rectangle (start -5 5) (end 5 -5)))
    (symbol "LM358_1_1" (pin input line (at -7.62 2.54 0)))
  )
)
"""

FOOTPRINT = """(footprint "SOIC-8_3.9x4.9mm_P1.27mm"
  (layer "F.Cu")
  (pad "1" smd rect (at -2.7 -1.905) (size 1.55 0.6))
)
"""


def make_client(handler: object, *, environment: str = "production") -> DigiKeyClient:
    transport = httpx.MockTransport(handler)  # type: ignore[arg-type]
    credentials = Credentials("client-id", "client-secret", environment)
    return DigiKeyClient(credentials, client=httpx.Client(transport=transport))


def test_search_maps_the_catalog_and_sorts_price_breaks() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("/oauth2/token"):
            return httpx.Response(200, json=TOKEN)
        return httpx.Response(200, json=SEARCH)

    parts = make_client(handler).search("LM358 SOIC")
    assert len(parts) == 1, "a record without a part number must be skipped"
    part = parts[0]
    assert part.number == "LM358DR"
    assert part.manufacturer == "Texas Instruments"
    assert part.stock == 12345
    assert [break_.quantity for break_ in part.prices] == [1, 10, 100]
    assert part.price_at(50).quantity == 10  # type: ignore[union-attr]
    assert part.price_at(1).unit_price == pytest.approx(0.62)  # type: ignore[union-attr]
    assert part.price_at(0) is None
    assert calls[0].endswith("/oauth2/token"), "the token is fetched before the query"


def test_the_token_is_reused_between_calls() -> None:
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        if request.url.path.endswith("/oauth2/token"):
            return httpx.Response(200, json=TOKEN)
        return httpx.Response(200, json=SEARCH)

    client = make_client(handler)
    client.search("a")
    client.search("b")
    assert sum(path.endswith("/oauth2/token") for path in requests) == 1


def test_the_sandbox_host_is_used_when_asked() -> None:
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        if request.url.path.endswith("/oauth2/token"):
            return httpx.Response(200, json=TOKEN)
        return httpx.Response(200, json=SEARCH)

    make_client(handler, environment="sandbox").search("x")
    assert hosts == ["sandbox-api.digikey.com", "sandbox-api.digikey.com"]


def test_product_details_are_mapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/oauth2/token"):
            return httpx.Response(200, json=TOKEN)
        return httpx.Response(200, json={"Product": SEARCH["Products"][0]})

    part = make_client(handler).product("LM358DR")
    assert part.number == "LM358DR"
    assert part.datasheet == "https://example.test/lm358.pdf"


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (429, "rate limit"),
        (404, "no record"),
        (500, "HTTP 500"),
    ],
)
def test_http_failures_are_reported_honestly(status: int, message: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/oauth2/token"):
            return httpx.Response(200, json=TOKEN)
        return httpx.Response(status, json={})

    with pytest.raises(PartsError, match=message):
        make_client(handler).search("x")


def test_bad_credentials_are_named() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "invalid_client"})

    with pytest.raises(PartsError, match="rejected the credentials"):
        make_client(handler).search("x")


def test_missing_credentials_explain_the_host_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DIGIKEY_CLIENT_ID", raising=False)
    monkeypatch.delenv("DIGIKEY_CLIENT_SECRET", raising=False)
    with pytest.raises(PartsError) as caught:
        DigiKeyClient.from_env()
    assert "DIGIKEY_CLIENT_ID" in str(caught.value)
    assert "never stores them" in str(caught.value)


def test_credentials_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DIGIKEY_CLIENT_ID", "id")
    monkeypatch.setenv("DIGIKEY_CLIENT_SECRET", "secret")
    monkeypatch.setenv("DIGIKEY_ENV", "sandbox")
    credentials = Credentials.from_env()
    assert credentials.environment == "sandbox"
    assert "secret" not in str(credentials), "credentials must not leak into a repr"


def test_an_unknown_environment_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DIGIKEY_CLIENT_ID", "id")
    monkeypatch.setenv("DIGIKEY_CLIENT_SECRET", "secret")
    monkeypatch.setenv("DIGIKEY_ENV", "staging")
    with pytest.raises(ConfigError, match="not a known host"):
        Credentials.from_env()


def test_only_api_sources_claim_a_tool_can_fetch() -> None:
    assert {source.key for source in fetchable()} == {"digikey"}
    snapeda = next(source for source in SOURCES if source.key == "snapeda")
    assert snapeda.access is Access.DOWNLOAD
    assert not snapeda.usable_by_a_tool, "SnapEDA has no public download API; say so"
    assert all(source.how for source in SOURCES)


def test_library_imports_a_real_symbol_file(tmp_path: Path) -> None:
    source = tmp_path / "LM358.kicad_sym"
    source.write_text(SYMBOL_LIB, encoding="utf-8")
    imported = imports.import_file(source, tmp_path / "libs", library="SnapEDA")
    assert imported.kind is imports.Kind.SYMBOL
    assert imported.library_id == "SnapEDA:LM358"
    assert imported.path.is_file()
    assert "LM358_0_1" not in imported.names, "drawing units are not separate symbols"


def test_library_imports_a_footprint(tmp_path: Path) -> None:
    source = tmp_path / "SOIC-8.kicad_mod"
    source.write_text(FOOTPRINT, encoding="utf-8")
    imported = imports.import_file(source, tmp_path / "libs", library="SnapEDA")
    assert imported.kind is imports.Kind.FOOTPRINT
    assert imported.library_id == "SnapEDA:SOIC-8_3.9x4.9mm_P1.27mm"
    assert imported.path.parent.name == "SnapEDA.pretty"


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("", id="empty"),
        pytest.param("(kicad_symbol_lib (version 1))", id="no-symbols"),
        pytest.param("just some prose", id="not-a-library"),
    ],
)
def test_a_file_that_would_add_nothing_is_refused(tmp_path: Path, text: str) -> None:
    source = tmp_path / "broken.kicad_sym"
    source.write_text(text, encoding="utf-8")
    with pytest.raises(KicadError):
        imports.import_file(source, tmp_path / "libs")


def test_importing_a_missing_file_names_it(tmp_path: Path) -> None:
    with pytest.raises(KicadError, match="no such file"):
        imports.import_file(tmp_path / "absent.kicad_sym", tmp_path / "libs")


def test_mcp_server_exposes_the_three_tools() -> None:
    from eng_harness.parts import mcp_server

    tools = asyncio.run(mcp_server.list_tools())
    names = {tool.name for tool in tools}
    assert names == {"search_parts", "get_part", "library_sources"}
    for tool in tools:
        assert tool.inputSchema["type"] == "object"


def test_mcp_call_without_credentials_returns_an_error_not_a_guess(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from eng_harness.parts import mcp_server

    monkeypatch.delenv("DIGIKEY_CLIENT_ID", raising=False)
    monkeypatch.delenv("DIGIKEY_CLIENT_SECRET", raising=False)
    result = asyncio.run(mcp_server.call_tool("search_parts", {"query": "LM358"}))
    assert result[0].text.startswith("error:")
    assert "DIGIKEY_CLIENT_ID" in result[0].text


def test_cli_parts_sources_lists_the_truth() -> None:
    result = CliRunner().invoke(app, ["parts", "sources", "--json"])
    assert result.exit_code == 0
    rows = json.loads(result.stdout)
    assert {row["key"] for row in rows} >= {"kicad", "digikey", "snapeda"}
    assert all(isinstance(row["tool_can_fetch"], bool) for row in rows)


def test_cli_parts_search_without_credentials_explains_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DIGIKEY_CLIENT_ID", raising=False)
    monkeypatch.delenv("DIGIKEY_CLIENT_SECRET", raising=False)
    result = CliRunner().invoke(app, ["parts", "search", "LM358"])
    assert result.exit_code == 1
    assert isinstance(result.exception, PartsError)
