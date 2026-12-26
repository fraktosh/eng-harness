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


# ------------------------------------------------------------------ the parts link


SCHEMATIC_WITH_MPN = """(kicad_sch (version 20231120) (generator eeschema)
  (symbol (lib_id "Device:R") (at 100 100 0) (unit 1)
    (property "Reference" "U1" (at 0 0 0))
    (property "Value" "LM358" (at 0 0 0))
    (property "Footprint" "Resistor_SMD:R_0603_1608Metric" (at 0 0 0))
    (property "MPN" "{mpn}" (at 0 0 0))
  )
)
"""


def schematic(tmp_path: Path, mpn: str | None = "LM358DR") -> object:
    from eng_harness import kicad

    text = SCHEMATIC_WITH_MPN.replace("{mpn}", mpn or "")
    if not mpn:
        text = "\n".join(line for line in text.splitlines() if '"MPN"' not in line) + "\n"
    path = tmp_path / "board.kicad_sch"
    path.write_text(text, encoding="utf-8")
    return kicad.read(path)


def part_client(handler: object) -> DigiKeyClient:
    return make_client(handler)


def details_handler(found: bool = True, status: int = 200) -> object:
    product = {
        "ManufacturerProductNumber": "LM358DR",
        "Manufacturer": {"Name": "Texas Instruments"},
        "QuantityAvailable": 500,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/oauth2/token"):
            return httpx.Response(200, json=TOKEN)
        if not found:
            return httpx.Response(404, json={})
        return httpx.Response(status, json={"Product": product})

    return handler


def test_the_mpn_is_read_from_the_property_and_not_from_the_value(tmp_path: Path) -> None:
    from eng_harness import kicad

    drawing = schematic(tmp_path, "LM358DR")
    assert drawing.components[0].mpn == "LM358DR"
    plain = kicad.read(tmp_path / "board.kicad_sch")
    assert plain.components[0].value == "LM358"
    assert schematic(tmp_path, None).components[0].mpn is None


def test_a_real_part_number_is_confirmed(tmp_path: Path) -> None:
    from eng_harness.parts.link import check_parts

    lookups, problems = check_parts(schematic(tmp_path), part_client(details_handler()))
    assert [lookup.found for lookup in lookups] == [True]
    assert lookups[0].part.stock == 500  # type: ignore[union-attr]
    assert not problems


def test_an_invented_part_number_is_an_error(tmp_path: Path) -> None:
    from eng_harness.parts.link import check_parts

    lookups, problems = check_parts(schematic(tmp_path), part_client(details_handler(found=False)))
    assert [lookup.found for lookup in lookups] == [False]
    assert any(problem.code == "unknown-mpn" for problem in problems)
    assert all(problem.reference == "U1" for problem in problems)


def test_a_missing_mpn_is_unverified_not_an_error(tmp_path: Path) -> None:
    from eng_harness.parts.link import check_parts

    _, problems = check_parts(schematic(tmp_path, None), part_client(details_handler()))
    assert [problem.code for problem in problems] == ["unverified-part"]
    assert problems[0].severity.value == "warning"


def test_one_query_per_distinct_part_number(tmp_path: Path) -> None:
    from eng_harness.parts.link import check_parts

    queries: list[str] = []
    base = details_handler()

    def counting(request: httpx.Request) -> httpx.Response:
        if not request.url.path.endswith("/oauth2/token"):
            queries.append(request.url.path)
        return base(request)  # type: ignore[operator]

    drawing = schematic(tmp_path)
    doubled = type(drawing)(
        path=drawing.path,  # type: ignore[attr-defined]
        version=drawing.version,  # type: ignore[attr-defined]
        components=drawing.components * 2,  # type: ignore[attr-defined]
    )
    lookups, _ = check_parts(doubled, part_client(counting))
    assert len(lookups) == 2
    assert len(queries) == 1, "the same MPN must not be looked up twice"


def test_an_api_failure_is_reported_once_and_stops_the_sweep(tmp_path: Path) -> None:
    from eng_harness.parts.link import check_parts

    _, problems = check_parts(schematic(tmp_path), part_client(details_handler(status=500)))
    unavailable = [problem for problem in problems if problem.code == "parts-unavailable"]
    assert len(unavailable) == 1
    assert "catalog could not be queried" in unavailable[0].message


def test_cli_check_parts_without_credentials_says_so(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("DIGIKEY_CLIENT_ID", raising=False)
    monkeypatch.delenv("DIGIKEY_CLIENT_SECRET", raising=False)
    board = tmp_path / "board.kicad_sch"
    board.write_text(SCHEMATIC_WITH_MPN.format(mpn="LM358DR"), encoding="utf-8")
    result = CliRunner().invoke(app, ["kicad", "check", str(board), "--parts"])
    assert result.exit_code == 1
    assert "parts-unavailable" in result.stdout or "DIGIKEY_CLIENT_ID" in result.stdout


# ------------------------------------------------------------------ the digikey-api backend


PRODUCT_JSON = {
    "description": {"product_description": "IC OPAMP GP 2 CIRCUIT 8SOIC"},
    "manufacturer": {"id": 1, "name": "Texas Instruments"},
    "manufacturer_product_number": "LM358DR",
    "quantity_available": 12345,
    "product_status": {"status": "Active"},
    "datasheet_url": "https://example.test/lm358.pdf",
    "product_variations": [
        {
            "digi_key_product_number": "296-1395-1-ND",
            "package_type": {"id": 1, "name": "Cut Tape"},
            "standard_pricing": [
                {"break_quantity": 10, "unit_price": 0.45},
                {"break_quantity": 1, "unit_price": 0.62},
            ],
        }
    ],
}


def real_product() -> object:
    ps = pytest.importorskip("digikey.v4.productsearch")
    return ps.Product.model_validate(PRODUCT_JSON)


def test_the_library_backend_maps_a_real_model() -> None:
    from eng_harness.parts import digikey_api

    part = digikey_api._map(real_product())
    assert part is not None
    assert part.number == "LM358DR"
    assert part.manufacturer == "Texas Instruments"
    assert part.description.startswith("IC OPAMP")
    assert part.status == "Active"
    assert part.stock == 12345
    assert part.datasheet == "https://example.test/lm358.pdf"
    assert [break_.quantity for break_ in part.prices] == [1, 10]
    assert part.source == digikey_api.BACKEND


def test_the_library_backend_reads_product_details() -> None:
    from eng_harness.parts import digikey_api

    ps = pytest.importorskip("digikey.v4.productsearch")
    details = ps.ProductDetails.model_validate({"product": PRODUCT_JSON})

    class FakeClient:
        def product_details(self, number: str) -> object:
            assert number == "LM358DR"
            return details

    part = digikey_api.LibraryClient(FakeClient()).product("LM358DR")
    assert part.number == "LM358DR"


def test_the_library_backend_reads_keyword_search() -> None:
    from eng_harness.parts import digikey_api

    ps = pytest.importorskip("digikey.v4.productsearch")
    response = ps.KeywordResponse.model_validate({"products": [PRODUCT_JSON]})

    class FakeClient:
        def keyword_search(self, text: str, **_: object) -> object:
            assert text == "LM358"
            return response

    parts = digikey_api.LibraryClient(FakeClient()).search("LM358")
    assert [part.number for part in parts] == ["LM358DR"]


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (Exception("404 Not Found"), "PartNotFound"),
        (Exception("not found for product"), "PartNotFound"),
        (Exception("503 Service Unavailable"), "PartsError"),
    ],
)
def test_library_failures_are_translated(error: Exception, expected: str) -> None:
    from eng_harness.parts import digikey_api

    class FakeClient:
        def product_details(self, number: str) -> object:
            raise error

    with pytest.raises(Exception) as caught:
        digikey_api.LibraryClient(FakeClient()).product("LM358DR")
    assert type(caught.value).__name__ == expected


def test_the_library_backend_is_preferred_when_installed() -> None:
    from eng_harness.parts import backends, digikey_api

    if not digikey_api.available():
        pytest.skip("digikey-api is not installed")
    assert backends.preferred() == "library"


def test_the_http_backend_can_be_forced(monkeypatch: pytest.MonkeyPatch) -> None:
    from eng_harness.parts import backends

    monkeypatch.setenv(backends.ENV, "http")
    assert backends.preferred() == "http"


def test_a_bogus_backend_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    from eng_harness.parts import backends

    monkeypatch.setenv(backends.ENV, "nonsense")
    with pytest.raises(ConfigError, match="not one of"):
        backends.preferred()


def test_asking_for_a_missing_library_backend_says_how_to_install(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from eng_harness.parts import backends, digikey_api

    monkeypatch.setattr(digikey_api, "available", lambda: False)
    monkeypatch.setenv(backends.ENV, "library")
    with pytest.raises(ConfigError, match="digikey-api is not installed"):
        backends.preferred()


def test_sandbox_is_read_from_either_spelling(monkeypatch: pytest.MonkeyPatch) -> None:
    from eng_harness.parts import digikey_api

    monkeypatch.delenv("DIGIKEY_ENV", raising=False)
    monkeypatch.setenv("DIGIKEY_CLIENT_SANDBOX", "true")
    assert digikey_api.sandbox_from_env()
    monkeypatch.delenv("DIGIKEY_CLIENT_SANDBOX")
    monkeypatch.setenv("DIGIKEY_ENV", "sandbox")
    assert digikey_api.sandbox_from_env()
    monkeypatch.setenv("DIGIKEY_ENV", "production")
    assert not digikey_api.sandbox_from_env()


def test_cli_reports_which_backend_it_would_use() -> None:
    result = CliRunner().invoke(app, ["parts", "sources"])
    assert result.exit_code == 0
    assert "backend:" in result.stdout
