"""What an agent may give for a place on SharePoint (openspec sharepoint-read-only, D6)."""

from urllib.parse import quote, unquote

import pytest

from lollo_outlook.sharepoint_paths import SHARING_LINK, BadPath, document, file_url, read

from .sharepoint import GUID, ONEDRIVE, SITES

HOST = f"https://{SITES}"


@pytest.mark.parametrize(
    ("given", "path"),
    [
        ("/sites/finance/Shared Documents/a.docx", "/sites/finance/Shared Documents/a.docx"),
        ("  /sites/finance/a.docx ", "/sites/finance/a.docx"),
        ("/sites/finance/", "/sites/finance"),
        ("/sites/finance/d'été/Σχέδιο #2 100%.xlsx", "/sites/finance/d'été/Σχέδιο #2 100%.xlsx"),
        # A path is never decoded: this is a name.
        ("/sites/finance/%2e%2e/hr/a.docx", "/sites/finance/%2e%2e/hr/a.docx"),
        ("/sites/finance/a%20b.docx", "/sites/finance/a%20b.docx"),
        # An address is, once.
        (f"{HOST}/sites/finance/Shared%20Documents/a.docx?web=1#x", "/sites/finance/Shared Documents/a.docx"),
        (f"{HOST}/sites/finance/d%27%C3%A9t%C3%A9%20%232%20100%25.xlsx", "/sites/finance/d'été #2 100%.xlsx"),
        (f"{HOST}/sites/finance/%252e%252e/hr/a.docx", "/sites/finance/%2e%2e/hr/a.docx"),
        ("HTTPS://EXAMPLE.sharepoint.com/sites/finance/a.docx", "/sites/finance/a.docx"),
        (f"{HOST}/:x:/r/sites/finance/Shared%20Documents/a.xlsx?d=w1&csf=1&web=1&e=Ab", "/sites/finance/Shared Documents/a.xlsx"),
        (f"{HOST}/:W:/R/teams/design/a.docx", "/teams/design/a.docx"),
    ],
)
def test_what_names_a_place(given, path):
    place = read(given, SITES)
    assert (place.host, place.path, place.document) == (SITES, path, "")


def test_a_onedrive_is_on_its_own_host():
    for given in ("/personal/alfred_example_com/Documents/a.docx", f"https://{ONEDRIVE}/personal/alfred_example_com/Documents/a.docx"):
        place = read(given, SITES)
        assert (place.host, place.site) == (ONEDRIVE, "/personal/alfred_example_com")
    for given in (f"{HOST}/personal/alfred_example_com/a.docx", f"https://{ONEDRIVE}/sites/finance/a.docx"):
        with pytest.raises(BadPath, match="not on that host"):
            read(given, SITES)


@pytest.mark.parametrize(
    ("link", "web"),
    [
        (f"{HOST}/sites/finance/_layouts/15/Doc.aspx?sourcedoc=%7B{GUID.upper()}%7D&file=a.docx&action=default", "/sites/finance"),
        (f"{HOST}/sites/finance/_layouts/15/doc.aspx?SourceDoc={GUID}", "/sites/finance"),
        (f"{HOST}/:w:/r/sites/finance/_layouts/15/Doc.aspx?sourcedoc=%7B{GUID}%7D&file=/sites/hr/x.docx", "/sites/finance"),
        (f"{HOST}/sites/finance/below/_layouts/15/Doc.aspx?sourcedoc={{{GUID}}}", "/sites/finance/below"),
    ],
)
def test_a_viewer_link_names_a_document_by_its_id(link, web):
    place = document(link, SITES)
    assert (place.site, place.web, place.path, place.document) == ("/sites/finance", web, "", GUID)


@pytest.mark.parametrize(
    "link",
    [
        f"{HOST}/sites/finance/_layouts/15/Doc.aspx",
        f"{HOST}/sites/finance/_layouts/15/Doc.aspx?sourcedoc=",
        f"{HOST}/sites/finance/_layouts/15/Doc.aspx?sourcedoc=5",
        f"{HOST}/sites/finance/_layouts/15/Doc.aspx?sourcedoc={GUID}')/x",
        f"{HOST}/sites/finance/_layouts/15/Doc.aspx?sourcedoc={GUID}&sourcedoc={GUID}",
        f"{HOST}/_layouts/15/Doc.aspx?sourcedoc={GUID}",
        "/sites/finance/_layouts/15/Doc.aspx?sourcedoc=" + GUID,
        f"{HOST}/sites/finance/_layouts/15/download.aspx?UniqueId={GUID}",
    ],
)
def test_a_viewer_link_without_one_good_id_is_refused(link):
    with pytest.raises(BadPath):
        read(link, SITES)


@pytest.mark.parametrize("kind", ["/:w:/s/finance/EaBcD", "/:x:/g/personal/alfred_example_com/EaBcD", "/:f:/s/finance/E?e=1", "/:b:/t/x/E"])
def test_a_sharing_link_is_refused_and_says_what_to_do(kind):
    for given in (HOST + kind, kind.partition("?")[0]):
        with pytest.raises(BadPath) as raised:
            read(given, SITES)
        assert str(raised.value) == SHARING_LINK and "the document's own address" in SHARING_LINK


@pytest.mark.parametrize(
    "given",
    [
        "/sites/finance/../hr/a.docx",
        "/sites/finance/./a.docx",
        "/sites/finance//a.docx",
        "/sites/finance/..",
        "//sites/finance/a.docx",
        "/sites/finance\\..\\hr/a.docx",
        "/sites/finance/a\x00.docx",
        "/sites/finance/a\nb.docx",
        "/sites/finance/a\x85b.docx",
        f"{HOST}/sites/finance/%2e%2e/hr/a.docx",
        f"{HOST}/sites/finance/../hr/a.docx",
        f"{HOST}/sites/finance/%2E./hr/a.docx",
        f"{HOST}/sites/finance%2f..%2fhr/a.docx",
        f"{HOST}/sites/finance/a%5c..%5cb",
        f"{HOST}/sites/finance/a%00.docx",
        f"{HOST}/sites/finance/a%0a.docx",
        f"{HOST}/sites/finance//a.docx",
        f"{HOST}/sites/finance/%ff.docx",
        f"{HOST}\t/sites/finance/a.docx",
        f"{HOST}/sites/finance/a.docx\n",
        f"{HOST}/:x:/r/sites/finance/../hr/a.docx",
        # Elsewhere.
        "http://example.sharepoint.com/sites/finance/a.docx",
        "https://other.sharepoint.com/sites/finance/a.docx",
        "https://example.sharepoint.com.example.net/sites/finance/a.docx",
        "https://example-admin.sharepoint.com/sites/finance/a.docx",
        "https://example.sharepoint.com:443/sites/finance/a.docx",
        "https://example.sharepoint.com:8443/sites/finance/a.docx",
        "https://alfred@example.sharepoint.com/sites/finance/a.docx",
        "https://example.sharepoint.com@example.net/sites/finance/a.docx",
        "https://example.net\\@example.sharepoint.com/sites/finance/a.docx",
        "https://[::1/sites/finance",
        "//example.sharepoint.com/sites/finance/a.docx",
        "file:///sites/finance/a.docx",
        "javascript:alert(1)",
        # No site.
        "/Shared Documents/a.docx",
        "/hr/a.docx",
        "/sites",
        "/",
        "",
        "sites/finance/a.docx",
        "a.docx",
        "/sites/finance/_layouts/15/viewlsts.aspx",
        "/sites/" + "a" * 2000,
        None,
        5,
    ],
)
def test_everything_else_is_refused(given):
    if isinstance(given, str) and given.endswith("a.docx\n"):
        assert read(given, SITES).path == "/sites/finance/a.docx"  # white space around it says nothing
        return
    with pytest.raises(BadPath):
        read(given, SITES)


def test_a_site_is_no_document():
    assert read("/sites/finance", SITES).path == "/sites/finance"
    with pytest.raises(BadPath, match="not a document"):
        document("/sites/finance", SITES)


def test_a_pages_own_site_is_what_precedes_its_library():
    assert read("/sites/finance/below/SitePages/Plan.aspx", SITES).web == "/sites/finance/below"
    assert read("/sites/finance/below/Shared Documents/a.docx", SITES).web == "/sites/finance"
    assert read("/sites/SitePages/a.docx", SITES).web == "/sites/SitePages"


@pytest.mark.parametrize("name", ["d'été", "Q3 100% #2", "Σχέδιο", "a''b", "a%27b", "a)b(c", "a&b=c?", "50%25"])
def test_a_name_goes_into_the_address_as_it_is(name):
    path = f"/sites/finance/{name}.xlsx"
    url = file_url(SITES, "/sites/finance", path)
    head, tail = f"{HOST}/sites/finance/_api/web/GetFileByServerRelativePath(decodedUrl=%27", "%27)"
    assert url.startswith(head) and url.endswith(tail)
    literal = url[len(head) : -len(tail)]
    assert not set(literal) & set("'()&?#/ ") and unquote(literal).replace("''", "'") == path
    assert literal == quote(path.replace("'", "''"), safe="")
