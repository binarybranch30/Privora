"""Edge cases for finding the policy page from a homepage (privora/discovery.py), using httpx.MockTransport."""
import asyncio

import httpx
import pytest

from privora.discovery import DiscoveryError, discover
from privora.live_fetch import page_text

SAFE_DPA = """<html><body><main><h1>Data Processing Addendum</h1>
<p>We will not use Customer Content to train or improve our models.</p>
<p>We retain Customer Content for 30 days and then delete it.</p></main></body></html>"""
OLD_DPA = """<html><body><main><h1>Data Processing Addendum (archived 2019)</h1>
<p>We will not use Customer Content to train or improve our models.</p>
<p>We retain Customer Content for 30 days and then delete it.</p></main></body></html>"""
NEW_DPA = """<html><body><main><h1>Data Processing Addendum</h1>
<p>We may use Customer Content to train and improve our models.</p>
<p>We retain Customer Content for 30 days and then delete it.</p></main></body></html>"""


def web(pages):
    """pages: {"host/path": html}. Unknown pages and robots.txt are 404."""
    async def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        body = pages.get(f"{request.headers['host']}{request.url.path}")
        if body is None:
            return httpx.Response(404)
        if callable(body):
            return await body()
        return httpx.Response(200, text=body, headers={"content-type": "text/html; charset=utf-8"})
    return httpx.MockTransport(handler)


async def resolve(_host):
    return "93.184.216.34"


def home(links):
    anchors = " ".join(f'<a href="{href}">{text}</a>' for href, text in links)
    return f"<html><head><title>Acme</title></head><body><main><p>Welcome to Acme.</p></main><footer>{anchors}</footer></body></html>"


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="EDGE-21: on user-content hosts missing from SHARED_SUFFIXES, another tenant's page is in scope and chosen")
async def test_another_tenants_page_on_a_shared_host_is_never_chosen():
    pages = {
        "acme.gitbook.io/": home([("https://someone-else.gitbook.io/legal/dpa", "Data Processing Addendum")]),
        "someone-else.gitbook.io/legal/dpa": SAFE_DPA,
    }
    found = await discover("acme.gitbook.io", transport=web(pages), resolve=resolve)
    assert found.chosen is None or found.chosen.url.startswith("https://acme.gitbook.io/"), found.chosen.url


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="EDGE-22: between two dated copies of one document, the first linked (archived) copy is chosen")
async def test_the_latest_dated_copy_is_chosen_over_an_archived_one():
    pages = {
        "acme.example/": home([("/legal/dpa/2019-03", "Data Processing Addendum"),
                               ("/legal/dpa/2025-06", "Data Processing Addendum")]),
        "acme.example/legal/dpa/2019-03": OLD_DPA,
        "acme.example/legal/dpa/2025-06": NEW_DPA,
    }
    found = await discover("acme.example", transport=web(pages), resolve=resolve)
    assert found.confident
    assert found.chosen.url == "https://acme.example/legal/dpa/2025-06", found.chosen.url


async def test_an_undated_copy_beats_a_dated_one():
    pages = {
        "acme.example/": home([("/legal/dpa/2019-03", "Data Processing Addendum"), ("/legal/dpa", "Data Processing Addendum")]),
        "acme.example/legal/dpa/2019-03": OLD_DPA,
        "acme.example/legal/dpa": NEW_DPA,
    }
    found = await discover("acme.example", transport=web(pages), resolve=resolve)
    assert found.chosen.url == "https://acme.example/legal/dpa"


async def test_a_site_that_moved_to_another_domain_is_followed():
    pages = {
        "acme.example/": None,
        "acme-ai.example/": home([("/legal/dpa", "Data Processing Addendum")]),
        "acme-ai.example/legal/dpa": SAFE_DPA,
    }

    async def moved():
        return httpx.Response(301, headers={"location": "https://acme-ai.example/"})
    pages["acme.example/"] = moved
    found = await discover("acme.example", transport=web(pages), resolve=resolve)
    assert found.confident and found.chosen.url == "https://acme-ai.example/legal/dpa"


async def test_a_page_that_needs_javascript_is_named_not_chosen():
    shell = '<html><body><div id="root"></div><script src="/app.js"></script></body></html>'
    pages = {"acme.example/": home([("/legal/dpa", "Data Processing Addendum")]), "acme.example/legal/dpa": shell}
    found = await discover("acme.example", transport=web(pages), resolve=resolve)
    assert found.chosen is None and not found.confident
    assert found.candidates[0].status == "MALFORMED_POLICY"


async def test_the_english_copy_is_preferred_among_languages():
    german = SAFE_DPA.replace("We will not use Customer Content", "Wir verwenden Kundeninhalte nicht")
    pages = {
        "acme.example/": home([("/de/legal/dpa", "Auftragsverarbeitung DPA"), ("/fr/legal/dpa", "DPA"), ("/en/legal/dpa", "Data Processing Addendum")]),
        "acme.example/de/legal/dpa": german, "acme.example/fr/legal/dpa": german, "acme.example/en/legal/dpa": SAFE_DPA,
    }
    found = await discover("acme.example", transport=web(pages), resolve=resolve)
    assert found.chosen.url == "https://acme.example/en/legal/dpa"


async def test_a_slow_site_ends_with_a_clear_message():
    async def slow():
        await asyncio.sleep(5)
        return httpx.Response(200, text=SAFE_DPA, headers={"content-type": "text/html"})
    pages = {"acme.example/": home([("/legal/dpa", "Data Processing Addendum")]), "acme.example/legal/dpa": slow}
    with pytest.raises(DiscoveryError, match="took too long"):
        await discover("acme.example", transport=web(pages), resolve=resolve, deadline=1)


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="EDGE-23: policy text in <div>, <dd>, <blockquote> or <h4> is dropped when the page also has <p> elements")
def test_policy_text_outside_paragraphs_is_read():
    html = """<html><body><main><h1>Data Processing Addendum</h1>
    <p>We will not use Customer Content to train our models.</p>
    <div class="clause">We may use Customer Content to train our models.</div></main></body></html>"""
    assert "We may use Customer Content to train our models." in page_text("text/html", html)
