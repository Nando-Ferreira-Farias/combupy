"""Listing the datasets in the registry, in the order they win when they disagree."""

from __future__ import annotations

from pathlib import Path

from combupy.data_contract import read_folder
from combupy.datasets import datasets
from combupy.facts import Dataset, DesiredState
from combupy.registry import Registry
from combupy.sync import sync

DATA = Path(__file__).parent / "testproject" / "data"


def test_the_registry_has_no_datasets_before_a_sync(registry: Registry) -> None:
    assert datasets() == []


def test_the_datasets_are_listed_as_they_win_by_priority_then_by_key(registry: Registry) -> None:
    for dataset in ("cl.curated", "test.sample", "test.other"):
        sync(read_folder(DATA / dataset).desired_state())
    sync(DesiredState(Dataset("aa.loader", "source", priority=10)))

    assert datasets() == [
        Dataset(
            "cl.curated",
            "curated",
            0,
            "America/Santiago",
            "Hand-maintained registry data for Chile: what no source provides.",
        ),
        Dataset("aa.loader", "source", 10),
        Dataset(
            "test.sample",
            "curated",
            10,
            "America/Santiago",
            "Biobío and Ñuble around the 2018 split, and two sites with their machines.",
        ),
        Dataset(
            "test.other",
            "source",
            100,
            "America/Santiago",
            "A second source, which disagrees with test.sample about site S.",
        ),
    ]
