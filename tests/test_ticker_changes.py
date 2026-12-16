"""Changing tickers: frozen fields, added dimensions with their defaults, and deleting tickers,
series and points.

The story is the generation ticker of `test_points`: hourly power generation by plant (sites of
the test project), fuel and scenario, in America/Santiago.
"""

from __future__ import annotations

import dataclasses
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
import sqlalchemy as sa

from combupy.registry import Registry
from combupy.sync import Claim, Dataset, DesiredState, RuleViolationError, Violation, sync
from combupy.timeseries import (
    Dimension,
    EntityDimension,
    QueryError,
    SeriesError,
    Ticker,
    TickerError,
    ValueDimension,
    add_dimension,
    create_ticker,
    delete_points,
    delete_series,
    delete_ticker,
    get_ticker,
    query,
    series_of,
    tickers,
    update_ticker,
    write_points,
)
from combupy.timeseries.points import PointWriter
from combupy.timeseries.store import TickerCounts, TickerStore
from tests.test_points import (
    GENERATION,
    NEW_YEARS_EVE_23H,
    at,
    diesel_of_site_s,
    plants,  # noqa: F401  (a fixture, used through pytestmark)
    point,
)
from tests.test_tickers import MARGINAL_COST, SPOT_PRICE, in_another_session, stored_data_table
from tests.testproject.models import Country, Machine, Site

pytestmark = pytest.mark.usefixtures("plants")

SOURCE = ValueDimension("source")
"""A dimension for the source of the data, which the tests add to the generation ticker."""


FROZEN_CHANGES = [
    {"code": "FGEN"},
    {"value_type": "int", "data_table": "generation_int"},
    {"time_axis_mode": "double", "data_table": "forecasts"},
    {"data_table": "gen"},
]
"""A change of each frozen field. A ticker whose points change kind needs a data table of that
kind."""


def update(code: str, changes: dict[str, str]) -> Ticker:
    """`update_ticker` of the ticker `code`, with `changes` by the names of `Ticker`'s fields, the
    new code as `code`."""
    keywords: dict[str, Any] = {
        "new_code" if field == "code" else field: value for field, value in changes.items()
    }
    return update_ticker(code, **keywords)


@pytest.mark.parametrize(
    ("changes", "problems"),
    [
        (
            {"code": "FGEN"},
            ["the ticker has series, so its code can't change from FPOWERGEN to FGEN"],
        ),
        (
            {"value_type": "int", "data_table": "generation_int"},
            [
                "the ticker has series, so its value type can't change from float to int",
                "the ticker has series, so its data table can't change from generation to"
                " generation_int",
            ],
        ),
        (
            {"time_axis_mode": "double", "data_table": "forecasts"},
            [
                "the ticker has series, so its time axis mode can't change from single to double",
                "the ticker has series, so its data table can't change from generation to"
                " forecasts",
            ],
        ),
        (
            {"data_table": "gen"},
            ["the ticker has series, so its data table can't change from generation to gen"],
        ),
    ],
)
def test_a_change_to_a_frozen_field_of_a_ticker_with_series_is_refused(
    registry: Registry, changes: dict[str, str], problems: list[str]
) -> None:
    write_points("FPOWERGEN", [point("cl.site.s", "diesel", at(1, 0), 10.0)])

    with pytest.raises(TickerError) as refused:
        update("FPOWERGEN", changes)

    assert refused.value.problems == problems
    assert get_ticker("FPOWERGEN") == GENERATION.normalized()
    assert diesel_of_site_s() == [point("cl.site.s", "diesel", at(1, 0), 10.0)]
    if "data_table" in changes:
        assert stored_data_table(registry, changes["data_table"]) is None


@pytest.mark.parametrize("changes", FROZEN_CHANGES)
def test_the_same_change_before_the_tickers_first_series_is_accepted(
    registry: Registry, changes: dict[str, str]
) -> None:
    expected = dataclasses.replace(GENERATION.normalized(), **changes)  # type: ignore[arg-type]

    assert update("FPOWERGEN", changes) == expected

    assert tickers() == [expected]
    table = stored_data_table(registry, expected.data_table)
    assert table is not None
    assert ("issue_ts" in table.columns) == (expected.time_axis_mode == "double")
    assert (
        table.columns["value"]
        == {"float": "double precision", "int": "bigint"}[expected.value_type]
    )


def test_a_ticker_whose_points_would_change_kind_in_its_data_table_is_refused() -> None:
    with pytest.raises(TickerError) as refused:
        update_ticker("FPOWERGEN", value_type="int")

    assert refused.value.problems == [
        "the data table generation holds float points, not int points"
    ]
    assert tickers() == [GENERATION.normalized()]


def test_a_new_code_that_another_ticker_has_is_refused() -> None:
    create_ticker(dataclasses.replace(GENERATION, code="FGEN"))

    with pytest.raises(TickerError) as refused:
        update_ticker("FPOWERGEN", new_code="FGEN")

    assert refused.value.problems == ["there is a ticker with the code FGEN already"]


def test_a_value_dimension_added_with_a_default_is_taken_by_every_existing_series() -> None:
    write_points(
        "FPOWERGEN",
        [
            point("cl.site.s", "diesel", at(1, 0), 10.0),
            point("cl.site.t", "coal", at(1, 0), 80.0),
        ],
    )

    added = add_dimension("FPOWERGEN", SOURCE, default="cen")

    assert added == dataclasses.replace(
        GENERATION.normalized(), dimensions=(*GENERATION.normalized().dimensions, SOURCE)
    )
    assert get_ticker("FPOWERGEN") == added
    write_points("FPOWERGEN", [point("cl.site.s", "diesel", at(1, 0), 11.0) | {"source": "own"}])
    assert query("FPOWERGEN").filter(
        power_plant=["cl.site.s", "cl.site.t"],
        fuel=["diesel", "coal"],
        scenario="avg",
        source=["cen", "own"],
    ).rows() == [
        point("cl.site.s", "diesel", at(1, 0), 10.0) | {"source": "cen"},
        point("cl.site.s", "diesel", at(1, 0), 11.0) | {"source": "own"},
        point("cl.site.t", "coal", at(1, 0), 80.0) | {"source": "cen"},
    ]


def test_a_query_must_state_an_added_dimension() -> None:
    write_points("FPOWERGEN", [point("cl.site.s", "diesel", at(1, 0), 10.0)])
    add_dimension("FPOWERGEN", SOURCE, default="cen")

    with pytest.raises(QueryError) as refused:
        diesel_of_site_s()

    assert refused.value.problems == [
        "every dimension needs an operation, and the dimension source has none"
    ]


@pytest.mark.parametrize(
    ("defaults", "problems"),
    [
        ({}, ["the ticker has series, so the new dimension source needs a default"]),
        ({"source": ""}, ["source: a value is required"]),
        ({"source": 3}, ["source: the value must be text, not 3"]),
        (
            {"source": "cen", "fuel": "diesel", "unit": "MWh"},
            ["fuel and unit name no new dimension, so they take no default"],
        ),
    ],
)
def test_a_dimension_added_to_a_ticker_with_series_without_a_right_default_is_refused(
    defaults: dict[str, object], problems: list[str]
) -> None:
    write_points("FPOWERGEN", [point("cl.site.s", "diesel", at(1, 0), 10.0)])
    dimensions = [*GENERATION.dimensions, SOURCE]

    with pytest.raises(TickerError) as refused:
        update_ticker("FPOWERGEN", dimensions=dimensions, defaults=defaults)

    assert refused.value.problems == problems
    assert get_ticker("FPOWERGEN") == GENERATION.normalized()
    assert diesel_of_site_s() == [point("cl.site.s", "diesel", at(1, 0), 10.0)]


def test_a_dimension_added_before_the_tickers_first_series_needs_no_default() -> None:
    add_dimension("FPOWERGEN", SOURCE)

    write_points("FPOWERGEN", [point("cl.site.s", "diesel", at(1, 0), 10.0) | {"source": "cen"}])

    assert query("FPOWERGEN").filter(
        power_plant="cl.site.s", fuel="diesel", scenario="avg", source="cen"
    ).rows() == [point("cl.site.s", "diesel", at(1, 0), 10.0) | {"source": "cen"}]


PLANT, FUEL, SCENARIO = GENERATION.dimensions


@pytest.mark.parametrize(
    ("dimensions", "problems"),
    [
        ([PLANT, FUEL], ["the dimension scenario can't be removed"]),
        ([FUEL, SCENARIO], ["the dimension power_plant can't be removed"]),
        (
            [PLANT, ValueDimension("energy_source"), SCENARIO],
            ["the dimension fuel can't be renamed energy_source"],
        ),
        (
            [FUEL, PLANT, SCENARIO],
            ["the dimensions can't be reordered: they are power_plant, fuel and scenario"],
        ),
        (
            [PLANT, SOURCE, FUEL, SCENARIO],
            ["the new dimension source must come after the existing ones"],
        ),
        (
            [EntityDimension("power_plant", Machine), FUEL, SCENARIO],
            ["the dimension power_plant can't change its entity type from site to machine"],
        ),
        (
            [PLANT, EntityDimension("fuel", Site), SCENARIO],
            ["the dimension fuel can't become an entity dimension"],
        ),
        (
            [ValueDimension("power_plant"), FUEL, SCENARIO],
            ["the dimension power_plant can't become a value dimension"],
        ),
        (
            [SCENARIO, ValueDimension("case"), SOURCE],
            [
                "the dimension power_plant can't be removed",
                "the dimension fuel can't be renamed case",
                "the dimensions can't be reordered: they are power_plant, fuel and scenario",
            ],
        ),
    ],
)
def test_removing_renaming_reordering_or_changing_dimensions_is_refused(
    dimensions: list[Dimension], problems: list[str]
) -> None:
    write_points("FPOWERGEN", [point("cl.site.s", "diesel", at(1, 0), 10.0)])

    with pytest.raises(TickerError) as refused:
        update_ticker(
            "FPOWERGEN",
            dimensions=dimensions,
            defaults={"source": "cen"} if SOURCE in dimensions else {},
        )

    assert refused.value.problems == problems
    assert get_ticker("FPOWERGEN") == GENERATION.normalized()


DEMAND = Ticker("FDEMAND", "Demand", "float", "single", "demand")
"""A ticker of demand, which starts with no dimension."""

COUNTRIES = Dataset("test.countries", kind="curated")


@pytest.fixture
def chile(request: pytest.FixtureRequest) -> Country:
    """Chile, a country, with the demand ticker created, and two points of demand."""
    request.getfixturevalue("plants")
    sync(DesiredState(COUNTRIES, claims=[Claim("cl", Country, "Chile")]))
    create_ticker(DEMAND)
    write_points(
        "FDEMAND", [{"ref_ts": at(1, 0), "value": 7.0}, {"ref_ts": at(1, 1), "value": 8.0}]
    )
    return Country.objects.get(key="cl")


@pytest.mark.parametrize("given_as", ["entity", "id", "key"])
def test_an_entity_dimension_added_with_a_default_is_taken_by_every_existing_series(
    chile: Country, given_as: str
) -> None:
    default = {"entity": chile, "id": chile.id, "key": "cl"}[given_as]

    added = add_dimension("FDEMAND", EntityDimension("country", Country), default=default)

    assert added.dimensions == (EntityDimension("country", "country"),)
    assert query("FDEMAND").filter(country=chile).rows() == [
        {"country": "cl", "ref_ts": at(1, 0), "value": 7.0},
        {"country": "cl", "ref_ts": at(1, 1), "value": 8.0},
    ]


@pytest.mark.parametrize(
    ("default", "problem"),
    [
        ("cl.site.s", "country: cl.site.s is a site, not a country"),
        ("ar", "country: there is no entity ar"),
        (10**9, "country: there is no entity with the id 1000000000"),
        (2.5, "country: an entity is given as an entity, an id or a key, not 2.5"),
    ],
)
@pytest.mark.usefixtures("chile")
def test_an_entity_dimension_added_with_a_wrong_default_is_refused(
    default: object, problem: str
) -> None:
    with pytest.raises(TickerError) as refused:
        add_dimension("FDEMAND", EntityDimension("country", Country), default=default)

    assert refused.value.problems == [problem]
    assert get_ticker("FDEMAND") == DEMAND
    assert query("FDEMAND").rows() == [
        {"ref_ts": at(1, 0), "value": 7.0},
        {"ref_ts": at(1, 1), "value": 8.0},
    ]


@pytest.mark.usefixtures("chile")
def test_an_added_dimension_of_an_entity_type_the_catalog_lacks_is_refused_for_that_alone() -> None:
    with pytest.raises(TickerError) as refused:
        add_dimension("FDEMAND", EntityDimension("country", "nation"), default="cl")

    assert refused.value.problems == ["the dimension country: there is no entity type nation"]


def test_an_entity_that_series_took_as_a_default_cannot_be_removed(chile: Country) -> None:
    add_dimension("FDEMAND", EntityDimension("country", Country), default=chile)

    with pytest.raises(RuleViolationError) as refused:
        sync(DesiredState(COUNTRIES, claims=[]))

    assert refused.value.violations == [
        Violation("test.countries", "cl: it can't be removed while series of FDEMAND use it")
    ]
    assert Country.objects.get(key="cl") == chile


def points_in(registry: Registry, data_table: str) -> int:
    """How many points the data table `data_table` holds, whichever tickers they belong to.

    Data tables have no foreign key to `series`, so this is how a test sees points that a
    deletion left behind."""
    schema = registry.settings.TIMESERIES_SCHEMA
    with registry.engine.connect() as connection:
        count = connection.execute(sa.text(f'SELECT count(*) FROM "{schema}".{data_table}'))
        return int(count.scalar_one())


def test_deleting_a_ticker_with_series_without_the_cascade_is_refused(registry: Registry) -> None:
    write_points("FPOWERGEN", [point("cl.site.s", "diesel", at(1, 0), 10.0)])

    with pytest.raises(TickerError) as refused:
        delete_ticker("FPOWERGEN")

    assert refused.value.problems == [
        "the ticker has series: delete it with cascade=True to delete them and their points too"
    ]
    assert tickers() == [GENERATION.normalized()]
    assert diesel_of_site_s() == [point("cl.site.s", "diesel", at(1, 0), 10.0)]


def test_a_ticker_without_series_is_deleted_without_the_cascade(registry: Registry) -> None:
    delete_ticker("FPOWERGEN")

    assert tickers() == []
    assert stored_data_table(registry, "generation") is not None
    with pytest.raises(LookupError, match="there is no ticker FPOWERGEN"):
        delete_ticker("FPOWERGEN")


def test_the_cascade_deletes_a_tickers_series_and_points_and_its_shared_data_table_stays(
    registry: Registry,
) -> None:
    create_ticker(SPOT_PRICE)
    create_ticker(MARGINAL_COST)
    write_points(
        "FSPOTPRICE",
        [
            {"node": node, "ref_ts": at(1, hour), "value": 50}
            for node in ("a", "b")
            for hour in (0, 1)
        ],
    )
    write_points("FMARGINALCOST", [{"node": "a", "source": "cen", "ref_ts": at(1, 0), "value": 40}])

    delete_ticker("FSPOTPRICE", cascade=True)

    assert tickers() == [MARGINAL_COST, GENERATION.normalized()]
    assert points_in(registry, "hourly_prices") == 1
    write_points("FMARGINALCOST", [{"node": "a", "source": "cen", "ref_ts": at(1, 1), "value": 41}])
    assert query("FMARGINALCOST").filter(node="a", source="cen").rows() == [
        {"node": "a", "source": "cen", "ref_ts": at(1, 0), "value": Decimal(40)},
        {"node": "a", "source": "cen", "ref_ts": at(1, 1), "value": Decimal(41)},
    ]
    create_ticker(SPOT_PRICE)
    assert query("FSPOTPRICE").filter(node=["a", "b"]).rows() == []


SITE_S_DIESEL = {"power_plant": "cl.site.s", "fuel": "diesel", "scenario": "avg"}
"""Site S's diesel generation in the average scenario: a series of the generation ticker."""


@pytest.fixture
def january(request: pytest.FixtureRequest) -> None:
    """Site S's diesel and coal generation at 23:00 on New Year's Eve, then at 00:00 and 12:00
    on January 1 and 2, in Santiago."""
    request.getfixturevalue("plants")
    write_points(
        "FPOWERGEN",
        [
            point("cl.site.s", fuel, ref_ts, value)
            for fuel in ("diesel", "coal")
            for value, ref_ts in enumerate(
                [NEW_YEARS_EVE_23H, at(1, 0), at(1, 12), at(2, 0), at(2, 12)]
            )
        ],
    )


def coal_of_site_s() -> list[dict[str, object]]:
    return query("FPOWERGEN").filter(power_plant="cl.site.s", fuel="coal", scenario="avg").rows()


@pytest.mark.usefixtures("january")
def test_deleting_a_series_deletes_its_points(registry: Registry) -> None:
    site_s = Site.objects.get(key="cl.site.s")
    coal = coal_of_site_s()

    delete_series("FPOWERGEN", SITE_S_DIESEL | {"power_plant": site_s})

    assert [series.dimensions for series in series_of("FPOWERGEN")] == [
        {"power_plant": site_s.id, "fuel": "coal", "scenario": "avg"}
    ]
    assert diesel_of_site_s() == []
    assert coal_of_site_s() == coal
    assert points_in(registry, "generation") == len(coal)


@pytest.mark.parametrize(
    ("series", "message"),
    [
        (
            SITE_S_DIESEL | {"fuel": "gas"},
            "there is no series of FPOWERGEN with power_plant cl.site.s, fuel gas and scenario avg",
        ),
        (
            SITE_S_DIESEL | {"power_plant": "cl.site.x"},
            "there is no series of FPOWERGEN with power_plant cl.site.x, fuel diesel and"
            " scenario avg",
        ),
    ],
)
@pytest.mark.usefixtures("january")
def test_deleting_a_series_that_does_not_exist_is_refused(
    registry: Registry, series: dict[str, object], message: str
) -> None:
    with pytest.raises(LookupError) as refused:
        delete_series("FPOWERGEN", series)

    assert str(refused.value) == message
    assert points_in(registry, "generation") == 10


@pytest.mark.usefixtures("january")
def test_a_series_named_wrongly_is_refused_with_every_mistake(registry: Registry) -> None:
    with pytest.raises(SeriesError) as refused:
        delete_series("FPOWERGEN", {"power_plant": 2.5, "fuel": 3, "plant": "cl.site.s"})

    assert str(refused.value) == (
        "the series of FPOWERGEN is refused:\n"
        "  the dimension scenario is missing\n"
        "  FPOWERGEN has no dimension plant\n"
        "  power_plant: an entity is given as an entity, an id or a key, not 2.5\n"
        "  fuel: the value must be text, not 3"
    )
    assert points_in(registry, "generation") == 10


def ref_ts_of(rows: list[dict[str, object]]) -> list[object]:
    return [row["ref_ts"] for row in rows]


@pytest.mark.usefixtures("january")
def test_deleting_points_over_a_range_deletes_only_the_series_points_from_its_start_until_its_end(
    registry: Registry,
) -> None:
    coal = coal_of_site_s()

    delete_points("FPOWERGEN", SITE_S_DIESEL, at(1, 0), at(2, 0))

    assert ref_ts_of(diesel_of_site_s()) == [NEW_YEARS_EVE_23H, at(2, 0), at(2, 12)]
    assert coal_of_site_s() == coal
    assert len(series_of("FPOWERGEN")) == 2


@pytest.mark.usefixtures("january")
def test_a_range_of_points_to_delete_may_be_open_on_either_side_and_have_plain_dates() -> None:
    delete_points("FPOWERGEN", SITE_S_DIESEL, until="2026-01-01")
    assert ref_ts_of(diesel_of_site_s()) == [at(1, 0), at(1, 12), at(2, 0), at(2, 12)]

    delete_points("FPOWERGEN", SITE_S_DIESEL, from_=date(2026, 1, 2))
    assert ref_ts_of(diesel_of_site_s()) == [at(1, 0), at(1, 12)]

    delete_points("FPOWERGEN", SITE_S_DIESEL)
    assert diesel_of_site_s() == []


def test_a_deletion_waits_for_a_write_of_the_tickers_points_and_deletes_them_too(
    registry: Registry,
) -> None:
    with registry.engine.begin() as connection:
        PointWriter(TickerStore(connection, registry)).write(
            "FPOWERGEN", [point("cl.site.s", "diesel", at(1, 0), 10.0)]
        )
        deletion = in_another_session(registry, lambda: delete_ticker("FPOWERGEN", cascade=True))

    deletion.result(timeout=10)
    assert tickers() == []
    assert points_in(registry, "generation") == 0


@pytest.mark.usefixtures("january")
def test_one_transaction_counts_a_tickers_series_and_points_and_changes_it_several_times(
    registry: Registry,
) -> None:
    with registry.engine.begin() as connection:
        store = TickerStore(connection, registry)
        assert store.counts("FPOWERGEN") == TickerCounts(series=2, points=10)

        store.add_dimension("FPOWERGEN", SOURCE, default="cen")
        PointWriter(store).write(
            "FPOWERGEN", [point("cl.site.t", "diesel", at(1, 0), 1.0) | {"source": "own"}]
        )
        store.delete_points("FPOWERGEN", SITE_S_DIESEL | {"source": "cen"}, until="2026-01-02")
        assert store.counts("FPOWERGEN") == TickerCounts(series=3, points=8)

        store.delete_series("FPOWERGEN", SITE_S_DIESEL | {"source": "cen"})
        store.update("FPOWERGEN", {"unit": "GWh"})
        assert store.counts("FPOWERGEN") == TickerCounts(series=2, points=6)

    assert get_ticker("FPOWERGEN").unit == "GWh"
    assert points_in(registry, "generation") == 6


def test_a_ticker_without_series_counts_none(registry: Registry) -> None:
    with registry.engine.begin() as connection:
        assert TickerStore(connection, registry).counts("FPOWERGEN") == TickerCounts(0, 0)


def test_deleting_a_double_axis_series_points_over_a_range_deletes_every_issue_of_them() -> None:
    create_ticker(Ticker("FDEMANDFC", "Demand forecast", "float", "double", "forecasts"))
    write_points(
        "FDEMANDFC",
        [
            {"ref_ts": at(2, hour), "issue_ts": at(1, issued), "value": float(hour + issued)}
            for hour in (0, 1)
            for issued in (0, 12)
        ],
    )

    delete_points("FDEMANDFC", {}, at(2, 0), at(2, 1))

    assert query("FDEMANDFC").all_issues().rows() == [
        {"ref_ts": at(2, 1), "issue_ts": at(1, 0), "value": 1.0},
        {"ref_ts": at(2, 1), "issue_ts": at(1, 12), "value": 13.0},
    ]
