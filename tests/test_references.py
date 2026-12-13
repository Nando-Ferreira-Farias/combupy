"""Code tables and typed entity references: attributes whose values come from a controlled list of
codes, or name another entity of a required entity type.

Machine m1 runs on a technology of the `technology` code table, and backs up a facility (a site or
another machine). Plain dates are local days in America/Santiago.
"""

from __future__ import annotations

import pytest

from combupy.sync import AttributeVersion, Claim, Dataset, DesiredState, sync
from tests.testproject.models import Machine, Site

pytestmark = pytest.mark.usefixtures("registry")

SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")

SITE_S = Claim("cl.site.s", Site, "Site S", start="2015-03-01")
M1 = Claim("cl.machine.m1", Machine, "Machine 1", start="2015-03-01")
M2 = Claim("cl.machine.m2", Machine, "Machine 2", start="2015-03-01")


def machine(**attributes: object) -> AttributeVersion:
    """A version of m1's machine attributes from 2015-03-01, operating unless `attributes` say
    otherwise."""
    return AttributeVersion(
        "cl.machine.m1", Machine, {"status": "operating", **attributes}, start="2015-03-01"
    )


def test_an_attribute_referencing_a_code_table_reads_back_its_code() -> None:
    desired = DesiredState(SAMPLE, claims=[M1], attributes=[machine(technology="solar")])
    sync(desired)

    [m1] = Machine.objects.as_of("2020-01-01")

    assert m1.technology == "solar"
    assert sync(desired).entries == ()


def test_an_attribute_referencing_entities_of_its_type_or_a_subtype_reads_back_their_keys() -> None:
    desired = DesiredState(
        SAMPLE,
        claims=[SITE_S, M1, M2],
        attributes=[
            machine(backs_up="cl.site.s"),
            AttributeVersion(
                "cl.machine.m2",
                Machine,
                {"status": "reserve", "backs_up": "cl.machine.m1"},
                start="2015-03-01",
            ),
        ],
    )
    sync(desired)

    machines = Machine.objects.as_of("2020-01-01")

    assert [(m.key, m.backs_up) for m in machines] == [
        ("cl.machine.m1", "cl.site.s"),
        ("cl.machine.m2", "cl.machine.m1"),
    ]
    assert sync(desired).entries == ()
