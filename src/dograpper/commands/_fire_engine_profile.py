"""`download --downloader fire-engine`: curl_cffi browser-fingerprint profile (ADR-0011).

The cascade is ``_httrack_profile.run_profile``, shared with the httrack profile; this
module only differs in the ``CurlCffiFetcher`` transport, the messages and the
headless rule.
"""
import logging

import click

from ..lib.fire_engine.fetcher import CurlCffiFetcher, CurlCffiMissing, split_proxy
from ..lib.manifest import Manifest
from ._httrack_profile import config_note, run_profile
from ._run_jar import RunJar

logger = logging.getLogger(__name__)

_SPA_MSG = ("fire-engine: the content looks client-rendered (SPA); it runs no "
            "JavaScript. Use --downloader wget --headless.")
_SOLVER_MSG = ("fire-engine: the site challenged the request even with a browser "
               "TLS fingerprint. --browser-login lets you pass the challenge in a browser "
               "window (with --cookies FILE, for the next runs too); or try --proxy with a "
               "different IP, or --downloader wget.")
_RELOGIN_MSG = ("fire-engine: the site still challenged the request after the browser "
                "login: the window's session did not pass the challenge. Run "
                "--browser-login again and press Enter once the site's own page shows; "
                "or try --proxy with a different IP, or --downloader wget.")


def _front_failed(discovered: bool, challenged: bool, logged_in: bool = False) -> str:
    if challenged:
        return _RELOGIN_MSG if logged_in else _SOLVER_MSG
    where = "every seed URL" if discovered else "the start URL"
    return (f"fire-engine: {where} was blocked by robots.txt, redirected out of scope "
            "or failed (see the report above).")


def run_fire_engine(url, output, depth, delay, include_extensions, headless, verbose,
                    policy_kw, from_config, discover, filters, previous: Manifest | None = None,
                    *, proxy, impersonate, cookies: str | None = None,
                    browser_login: bool = False):
    """run_profile over a curl_cffi transport, an update when `previous` is given. `cookies`
    and `browser_login` are run_httrack's (#152): the transport keeps cookies in the run's
    jar alone, and the login window presents the transport's identity (its probe), never
    replacing it, through the same --proxy. Returns (downloaded, kept unchanged, report
    lines, file -> URL fetched, file -> record)."""
    if headless:
        raise click.ClickException(
            "fire-engine: --headless is not supported (it runs its own "
            "browser-fingerprint transport). Omit --headless.")
    # once per run, an empty one too (#183): the handshake still names the profile
    if policy_kw.get('user_agent') is not None:
        logger.warning("fire-engine: the User-Agent you gave replaces the %s profile's and "
                       "drops its sec-ch-ua client hints; the TLS fingerprint stays %s's.",
                       impersonate, impersonate)

    def make_fetcher(policy):  # past run_profile's usage checks: a refused run reads no jar
        fetcher = CurlCffiFetcher(policy, proxy=proxy, impersonate=impersonate,
                                  user_agent=policy_kw.get('user_agent'))
        # the window presents the fetcher's identity: the jar comes after the fetcher
        _, fetcher.cookies = run.open(policy, probe=fetcher.probe_identity,
                                      proxy=split_proxy(proxy) if proxy else None)
        return fetcher

    # curl_cffi is imported by the first session: the login's probe, robots.txt, or
    # discovery under --no-robots
    try:
        with RunJar(url, cookies, config_note('cookies' in from_config), browser_login,
                    always=True) as run:
            return run_profile(
                "fire-engine", make_fetcher, url, output, depth, delay, include_extensions,
                verbose, policy_kw, from_config, discover, filters, previous,
                front_failed=lambda d, c: _front_failed(d, c, browser_login),
                fallback=_SPA_MSG)
    except CurlCffiMissing as e:
        raise click.ClickException(str(e))
