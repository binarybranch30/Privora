"""Discovery against a fake company website served through the real hardened fetcher."""
import httpx
import pytest

from privora.discovery import DiscoveryError, discover

FOOTER = """<footer><a href="/privacy">Privacy Policy</a> <a href="/legal">Legal</a> <a href="/careers">Careers</a>
<a href="/blog/how-we-protect-your-data">How we protect your data</a></footer>"""
PAGES = {
    "/": f"<html><head><meta property='og:site_name' content='Acme AI'><title>Acme</title></head><body><main><p>Welcome</p></main>{FOOTER}</body></html>",
    "/legal": """<html><body><main><h1>Legal</h1><p>All our terms in one place for customers and partners.</p></main>
        <a href="/legal/dpa">Data Processing Addendum</a> <a href="/legal/applicant-privacy">Applicant privacy notice</a></body></html>""",
    "/legal/dpa": """<html><body><main><h1>Data Processing Addendum</h1>
        <p>Acme will not use Customer Content to train or improve its models.</p>
        <p>Acme retains Customer Content for 30 days and then deletes it.</p></main></body></html>""",
    "/privacy": """<html><body><main><h1>Privacy Policy</h1>
        <p>We may use your personal information to train and improve our AI models.</p>
        <p>We retain your personal information for as long as your account is active.</p>
        <p>We may share your information with our partners and advertisers.</p></main></body></html>""",
    "/legal/applicant-privacy": """<html><body><main><h1>Applicant privacy notice</h1>
        <p>We retain applicant data for 2 years. We do not use applicant data to train models.</p></main></body></html>""",
    "/blog/how-we-protect-your-data": """<html><body><main><h1>How we protect your data</h1>
        <p>We never use customer content to train our models, and we delete it after 7 days.</p></main></body></html>""",
    "/careers": "<html><body><main><p>Join us to build the future of AI and data.</p></main></body></html>",
}


def site(pages):
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        body = pages.get(request.url.path)
        if body is None:
            return httpx.Response(404)
        return httpx.Response(200, text=body, headers={"content-type": "text/html; charset=utf-8"})
    return httpx.MockTransport(handler)


async def resolve(_host):
    return "93.184.216.34"


async def test_picks_the_data_processing_terms_over_the_consumer_policy():
    found = await discover("acme.example", transport=site(PAGES), resolve=resolve)
    assert found.name == "Acme AI"
    assert found.confident and found.chosen.url == "https://acme.example/legal/dpa"
    assert found.chosen.kind == "data processing terms"
    urls = {candidate.url for candidate in found.candidates}
    assert "https://acme.example/privacy" in urls                      # considered, ranked lower
    assert not any("blog" in url or "careers" in url or "applicant" in url for url in urls)


async def test_only_a_general_privacy_policy_is_not_enough_to_be_sure():
    pages = {path: body for path, body in PAGES.items() if path not in {"/legal", "/legal/dpa"}}
    found = await discover("https://acme.example/", transport=site(pages), resolve=resolve)
    assert found.chosen is not None and found.chosen.url == "https://acme.example/privacy"
    assert found.confident is False                                     # the person is asked to choose


async def test_rejects_addresses_that_are_not_public_websites():
    for bad in ("http://acme.example", "https://10.0.0.1", "localhost", "https://acme.example:8443"):
        with pytest.raises(DiscoveryError):
            await discover(bad, transport=site(PAGES), resolve=resolve)
