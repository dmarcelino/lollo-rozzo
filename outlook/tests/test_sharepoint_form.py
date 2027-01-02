"""What the page makes of a link in the SharePoint form (openspec sharepoint-read-only,
D7). sharepoint_form.test.mjs runs the same cases through the page's script."""

import json
from pathlib import Path

import pytest

from lollo_outlook.levels import Policy, apply_update, sharepoint_address, site_entry
from lollo_outlook.sharepoint_form import tidy

CASES = json.loads((Path(__file__).parent / "sharepoint_form_cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES, ids=[case["why"] for case in CASES])
def test_a_form_as_typed_gives_the_address_and_the_sites(case):
    gives = {"address": "", "sites": [], "whole": [], "elsewhere": [], "unnamed": [], **case["gives"]}
    read = tidy(case.get("address", ""), case.get("sites", ""), case.get("shown", ""), case.get("for", ""))
    assert read.address == gives["address"]
    assert list(read.sites) == gives["sites"]
    assert list(read.whole) == gives["whole"]
    assert [list(pair) for pair in read.elsewhere] == gives["elsewhere"]
    assert list(read.unnamed) == gives["unnamed"]
    # Again changes nothing more, and what was understood is what the strict policy takes.
    again = tidy(read.address, "\n".join(read.sites))
    assert (again.address, again.sites, again.whole) == (read.address, read.sites, ())
    if sharepoint_address(read.address) and all(site_entry(site) for site in read.sites):
        body = {"levels": {"sharepoint": "readonly"}, "sharepointAddress": read.address, "sharepointSites": list(read.sites)}
        assert apply_update(Policy(), body).sharepoint_sites == read.sites
