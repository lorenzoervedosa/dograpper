"""--browser-login (#171): a headed Chromium login before the httrack profile's run.

Playwright is a double (CI has no browser and no display); the site is the local `server`
fixture, whose request log shows what the run sent. No network.
"""

import json
import logging
import socket
import sys
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from dograpper.cli import cli

LOGIN_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/141.0.0.0 Safari/537.36")
LOGIN_COOKIE = {"name": "sess", "value": "L0GIN", "domain": "127.0.0.1", "path": "/",
                "expires": -1, "httpOnly": True, "secure": False, "sameSite": "Lax"}
WORDS = " ".join(["documentation"] * 40)
FAST = ["--disable-security-limits", "--max-conn-rate", "1000"]


def _page(link):
    return (f'<html><body><h1>Docs</h1><p>{WORDS}</p><a href="{link}">{link}</a>'
            "</body></html>").encode()


@pytest.fixture
def site(server):
    """A two-page site whose every request is logged as (path, headers)."""
    base, script, _ = server
    log = []

    def logged(path, reply):
        def answer(headers):
            log.append((path, dict(headers.items())))
            return reply
        return answer

    script["/robots.txt"] = logged("/robots.txt", (404, {}, b""))
    for path, link in (("/docs/", "a.html"), ("/docs/a.html", "./")):
        script[path] = logged(path, (200, {"Content-Type": "text/html"}, _page(link)))
    return base, log


def _playwright(monkeypatch, log, cookies):
    """A mocked Playwright for the login window, its context holding `cookies`; records how
    many requests the site had seen (`log`) when the browser launched."""
    monkeypatch.setenv("DISPLAY", ":0")
    sync_api = MagicMock()
    pw = sync_api.sync_playwright.return_value.__enter__.return_value
    browser = MagicMock()
    launched = []
    pw.chromium.launch.side_effect = lambda **kw: launched.append((kw, len(log))) or browser
    ctx = browser.new_context.return_value
    page = ctx.new_page.return_value
    page.evaluate.return_value = LOGIN_UA
    ctx.cookies.return_value = cookies
    monkeypatch.setitem(sys.modules, "playwright", MagicMock())
    monkeypatch.setitem(sys.modules, "playwright.sync_api", sync_api)
    return launched, browser, page


@pytest.fixture
def headed(monkeypatch, site):
    return _playwright(monkeypatch, site[1], [LOGIN_COOKIE])


def login(base, out, *args, stdin="\n", downloader="httrack"):
    return CliRunner().invoke(cli, ["download", f"{base}/docs/", "-o", str(out),
                                    "--downloader", downloader, "--browser-login", *FAST,
                                    *args], input=stdin)


# the failures of the login are the same under fire-engine (#152), after its probe
DOWNLOADERS = pytest.mark.parametrize("downloader", ["httrack", "fire-engine"])


def _needs(downloader):
    if downloader == "fire-engine":
        pytest.importorskip("curl_cffi")


def test_the_login_runs_first_and_its_cookies_and_ua_go_on_every_request(site, headed,
                                                                         tmp_path):
    base, log = site
    launched, browser, page = headed

    res = login(base, tmp_path / "m")

    assert res.exit_code == 0, res.output
    assert launched == [({"headless": False}, 0)]  # headed, before any request of the run
    page.goto.assert_called_once()
    assert page.goto.call_args.args[0] == f"{base}/docs/"
    browser.close.assert_called_once()
    assert [path for path, _ in log] == ["/robots.txt", "/docs/", "/docs/a.html"]
    assert {h["User-Agent"] for _, h in log} == {LOGIN_UA}
    assert {h["Cookie"] for _, h in log} == {"sess=L0GIN"}
    assert "L0GIN" not in res.output


def test_with_cookies_the_login_jar_is_saved_for_reuse(site, headed, tmp_path):
    base, _ = site
    jar = tmp_path / "cookies.txt"

    res = login(base, tmp_path / "m", "--cookies", str(jar))

    assert res.exit_code == 0, res.output
    assert "#HttpOnly_127.0.0.1\tFALSE\t/\tFALSE\t0\tsess\tL0GIN\n" in jar.read_text()


@DOWNLOADERS
def test_without_playwright_the_login_exits_1_naming_the_fix(site, tmp_path, monkeypatch,
                                                             downloader):
    _needs(downloader)
    monkeypatch.setenv("DISPLAY", ":0")
    base, log = site
    with patch.dict(sys.modules, {"playwright": None, "playwright.sync_api": None}):
        res = login(base, tmp_path / "m", downloader=downloader)
    assert res.exit_code == 1
    assert "--browser-login needs Playwright" in res.output
    assert "uv sync --extra headless" in res.output and log == []


@DOWNLOADERS
def test_without_a_display_the_login_exits_1_naming_the_fix(site, headed, tmp_path,
                                                             monkeypatch, downloader):
    _needs(downloader)
    base, log = site
    launched, _, _ = headed
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)

    res = login(base, tmp_path / "m", downloader=downloader)

    assert res.exit_code == 1
    assert "no display" in res.output and "--cookies" in res.output
    assert launched == [] and log == []


@DOWNLOADERS
def test_no_enter_to_press_exits_1(site, headed, tmp_path, downloader):
    _needs(downloader)
    base, log = site
    res = login(base, tmp_path / "m", stdin="", downloader=downloader)
    assert res.exit_code == 1
    assert "press Enter" in res.output and log == []


@pytest.mark.parametrize("given", [["--user-agent", "X/1"], ["--user-agent", ""],
                                   ["--header", "User-Agent: X/1"]])
def test_a_user_agent_beside_the_login_is_a_usage_error(site, headed, tmp_path, given):
    """The login's cookies are tied to the browser's own User-Agent (#171 decisions)."""
    base, log = site
    launched, _, _ = headed
    res = login(base, tmp_path / "m", *given)
    assert res.exit_code == 2
    assert "--browser-login both set the User-Agent" in res.output
    assert launched == [] and log == []


# -- the fire-engine twin (#152): the window presents the impersonated identity -------------

CLEARANCE = {"name": "cf_clearance", "value": "CL34R", "domain": "127.0.0.1", "path": "/",
             "expires": -1, "httpOnly": True, "secure": False, "sameSite": "Lax"}
IDENTITY = ("user-agent", "sec-ch-ua", "sec-ch-ua-mobile", "sec-ch-ua-platform")
CHALLENGE = (403, {"cf-mitigated": "challenge", "Content-Type": "text/html"},
             b"<html><head><title>Just a moment...</title></head></html>")


def _guard(script, site=""):
    """The two-page site behind a challenge, at `site` (a forward proxy's absolute URIs) or
    the server itself: without the clearance cookie each page is the WAF's 403
    interstitial; /docs/a.html sets a cookie of its own mid-crawl. Returns the request log."""
    pytest.importorskip("curl_cffi")
    log = []

    def page(path, link, extra):
        def answer(headers):
            log.append((path, {k.lower(): v for k, v in headers.items()}))
            if "cf_clearance=CL34R" not in (headers.get("Cookie") or ""):
                return CHALLENGE
            return 200, {"Content-Type": "text/html", **extra}, _page(link)
        return answer

    script[site + "/robots.txt"] = (404, {}, b"")
    script[site + "/docs/"] = page("/docs/", "a.html", {})
    script[site + "/docs/a.html"] = page("/docs/a.html", "./", {"Set-Cookie": "mid=M1D; Path=/"})
    return log


@pytest.fixture
def guarded(server):
    base, script, _ = server
    return base, _guard(script)


@pytest.fixture
def window(monkeypatch, guarded):
    """The mocked login window, its context holding the clearance a person got."""
    launched, browser, _ = _playwright(monkeypatch, guarded[1], [CLEARANCE])
    return launched, browser


def fire(base, out, *args, stdin="\n", verbose=False):
    return CliRunner().invoke(cli, [*(["-v"] if verbose else []), "download", f"{base}/docs/",
                                    "-o", str(out), "--downloader", "fire-engine", *FAST,
                                    *args], input=stdin)


def test_fire_engine_login_passes_the_challenge_with_the_impersonated_identity(
        guarded, window, tmp_path, caplog):
    base, log = guarded
    launched, browser = window
    jar, out = tmp_path / "cookies.txt", tmp_path / "m"
    caplog.set_level(logging.DEBUG)

    res = fire(base, out, "--browser-login", "--cookies", str(jar), "--changes", verbose=True)

    assert res.exit_code == 0, res.output
    assert "Files downloaded: 2" in res.output
    assert launched == [({"headless": False}, 0)]  # before any request of the run
    assert [path for path, _ in log] == ["/docs/", "/docs/a.html"]
    assert {h["cookie"] for _, h in log} == {"cf_clearance=CL34R"}
    # the window was asked to present what the crawl sends: the probe's identity
    sent = {name: h[name] for name in IDENTITY for _, h in log if name in h}
    assert "Chrome/" in sent["user-agent"] and LOGIN_UA != sent["user-agent"]
    assert all({n: h[n] for n in IDENTITY if n in h} == sent for _, h in log)
    hints = {n: v for n, v in sent.items() if n != "user-agent"}
    assert browser.new_context.call_args.kwargs == {"user_agent": sent["user-agent"],
                                                    "extra_http_headers": hints}
    # the jar, the mid-crawl Set-Cookie included, goes to --cookies FILE
    saved = jar.read_text()
    assert "\tcf_clearance\tCL34R\n" in saved and "\tmid\tM1D\n" in saved
    shown = (res.output + caplog.text + (out / ".dograpper-manifest.json").read_text()
             + (out / "hts-changes.json").read_text())
    for secret in ("CL34R", "M1D", sent["user-agent"]):
        assert secret not in shown


def test_fire_engine_reuses_the_saved_cookies_without_a_window(guarded, window, tmp_path):
    base, log = guarded
    launched, _ = window
    jar = tmp_path / "cookies.txt"
    assert fire(base, tmp_path / "m1", "--browser-login", "--cookies", str(jar)).exit_code == 0
    launched.clear()

    res = fire(base, tmp_path / "m2", "--cookies", str(jar))

    assert res.exit_code == 0, res.output
    assert launched == [] and "Files downloaded: 2" in res.output
    assert log[-1][1]["cookie"] == "cf_clearance=CL34R; mid=M1D"


def test_fire_engine_without_the_login_exits_1_suggesting_it(guarded, tmp_path):
    base, _ = guarded
    res = fire(base, tmp_path / "m", "--retries", "0")
    assert res.exit_code == 1
    assert "--browser-login lets you" in res.output and "planned" not in res.output
    assert "after the browser login" not in res.output  # the text for a run that logged in
    assert "--proxy" in res.output and "--downloader wget" in res.output
    assert not [p for p in (tmp_path / "m").rglob("*") if p.is_file()
                and b"Just a moment" in p.read_bytes()]  # the challenge is never mirrored


def test_fire_engine_login_through_a_proxy_keeps_its_credentials_out(server, monkeypatch,
                                                                     tmp_path, caplog):
    """The `server` fixture is the forward proxy: the run's requests reach the site through
    it, the window is opened through it too, with the credentials apart from the URL (a
    clearance cookie may be tied to the IP address), and they appear nowhere the run writes
    or logs. The probe never uses it (test_fire_engine.py)."""
    proxy, script, _ = server
    site = "http://docs.example.invalid"
    log = _guard(script, site)
    _, browser, _ = _playwright(monkeypatch, log,
                                [{**CLEARANCE, "domain": "docs.example.invalid"}])
    out = tmp_path / "m"
    caplog.set_level(logging.DEBUG)

    res = fire(site, out, "--browser-login", "--changes", "--proxy",
               proxy.replace("http://", "http://user:s3cret@"), verbose=True)

    assert res.exit_code == 0, res.output
    assert {h["cookie"] for _, h in log} == {"cf_clearance=CL34R"}
    assert browser.new_context.call_args.kwargs["proxy"] == {
        "server": proxy, "username": "user", "password": "s3cret"}
    shown = (res.output + caplog.text + (out / ".dograpper-manifest.json").read_text()
             + (out / "hts-changes.json").read_text())
    assert "s3cret" not in shown and "CL34R" not in shown


@pytest.mark.parametrize("given", [["--user-agent", "X/1"], ["--header", "User-Agent: X/1"]])
def test_fire_engine_login_presents_an_explicit_user_agent(guarded, window, tmp_path, given):
    """Under fire-engine the User-Agent is the run's, never the browser's: one given is what
    the window presents and the crawl sends; httrack still refuses the pair (above)."""
    base, log = guarded
    _, browser = window
    res = fire(base, tmp_path / "m", "--browser-login", *given)
    assert res.exit_code == 0, res.output
    assert browser.new_context.call_args.kwargs == {"user_agent": "X/1",
                                                    "extra_http_headers": {}}
    assert {h["user-agent"] for _, h in log} == {"X/1"}


def test_sync_under_fire_engine_takes_the_login_and_the_jar(guarded, window, tmp_path):
    """sync forwards download's flags: the same login, the same jar (#152)."""
    base, log = guarded
    jar, out = tmp_path / "cookies.txt", tmp_path / "m"
    res = CliRunner().invoke(cli, ["sync", f"{base}/docs/", "-o", str(out), "--downloader",
                                   "fire-engine", "--browser-login", "--cookies", str(jar),
                                   *FAST], input="\n")
    assert res.exit_code == 0, res.output
    assert {h["cookie"] for _, h in log} == {"cf_clearance=CL34R"}
    assert "\tmid\tM1D\n" in jar.read_text()


def test_browser_headers_stays_httrack_only_beside_the_login(tmp_path):
    res = CliRunner().invoke(cli, ["download", "http://127.0.0.1:9/docs/", "-o",
                                   str(tmp_path / "m"), "--downloader", "fire-engine",
                                   "--browser-login", "--no-browser-headers"])
    assert res.exit_code == 2
    assert "--browser-headers/--no-browser-headers requires --downloader httrack" in res.output


@pytest.mark.parametrize("given", [["--user-agent", ""], ["--header", "User-Agent:"],
                                   ["--user-agent", "   "], ["--user-agent", "\t"]])
def test_fire_engine_login_refuses_an_empty_user_agent(tmp_path, given):
    """A browser window always sends a User-Agent: it cannot present the empty one the crawl
    would send (curl drops a blank one too), so the pair is a usage error, before any
    request (#152)."""
    res = CliRunner().invoke(cli, ["download", "http://127.0.0.1:9/docs/", "-o",
                                   str(tmp_path / "m"), "--downloader", "fire-engine",
                                   "--browser-login", *given])
    assert res.exit_code == 2
    assert "--browser-login cannot present an empty or blank User-Agent" in res.output
    assert "(from .dograpper.json)" not in res.output  # given on the command line


def test_fire_engine_probe_that_cannot_listen_exits_1_in_one_line(site, headed, tmp_path,
                                                                  monkeypatch):
    """A loopback the probe cannot bind is a one-line error (exit 1), as every other probe
    failure, before the window and any request (adversarial review 1 of #152, S3-5)."""
    base, log = site
    launched, _, _ = headed

    def refuse(*a, **kw):
        raise OSError(99, "Cannot assign requested address")

    monkeypatch.setattr(socket, "create_server", refuse)
    res = login(base, tmp_path / "m", downloader="fire-engine")

    assert res.exit_code == 1 and isinstance(res.exception, SystemExit), res.exception
    assert ("fire-engine: the identity probe on 127.0.0.1 failed: OSError: [Errno 99] "
            "Cannot assign requested address") in res.output
    assert launched == [] and log == []


def test_fire_engine_challenged_after_the_login_says_so(guarded, monkeypatch, tmp_path):
    """A run that already used --browser-login, and still meets the challenge, is told the
    window's session did not pass it, not to use the flag it used (adversarial review 1 of
    #152, S3-6)."""
    base, log = guarded
    _playwright(monkeypatch, log, [])  # the person pressed Enter before passing it
    res = fire(base, tmp_path / "m", "--browser-login", "--retries", "0")
    assert res.exit_code == 1
    assert "after the browser login" in res.output
    assert "--browser-login lets you" not in res.output and "--proxy" in res.output


def test_fire_engine_login_refuses_a_blank_user_agent_from_the_config(tmp_path):
    """The blank User-Agent's usage error says where it came from, as every other value of
    .dograpper.json does (adversarial review 2 of #152, S3-B)."""
    cfg = tmp_path / "c.json"
    cfg.write_text(json.dumps({"download": {"user-agent": "   "}}))
    res = CliRunner().invoke(cli, ["--config", str(cfg), "download", "http://127.0.0.1:9/docs/",
                                   "-o", str(tmp_path / "m"), "--downloader", "fire-engine",
                                   "--browser-login"])
    assert res.exit_code == 2
    assert "cannot present an empty or blank User-Agent" in res.output
    assert "(from .dograpper.json)" in res.output
