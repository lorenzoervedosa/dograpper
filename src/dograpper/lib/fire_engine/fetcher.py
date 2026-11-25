"""Browser-fingerprint transport for the fire-engine downloader (ADR-0011).

``CurlCffiFetcher`` subclasses the httrack ``Fetcher`` and swaps only the wire
call for ``curl_cffi`` with TLS/HTTP-2 impersonation. Every other behaviour --
pacing (connection rate, bandwidth, per-host gap, Retry-After gate), retry,
challenge detection and robots.txt -- is inherited unchanged.

curl hands over the body as it arrived (its decoding is off): the size cap holds in
its writer, and ``Fetcher.get`` decodes it with the bounded httrack decoder, so a
compressed body meets the same limits as on the stdlib path. The same writer asks a
``stop`` predicate (``Fetcher.get``, HTTrack ``-%s``) at the first chunk and aborts the
transfer when it says so, before any of the body is kept.

``curl_cffi`` is an optional native dependency (contract 1 / ADR-0004): it is
imported lazily, only when a session is first created.
"""
import math
import socket
import threading
from urllib.parse import unquote, urlunsplit

from ...utils.http_headers import merge_headers
from ...utils.redact import redact_url
from ..httrack.fetcher import MAX_BODY_BYTES, Fetcher, wire_host

# Of the httrack request headers, only the request-specific ones go to curl, the jar's
# Cookie among them (#152); the impersonated browser sends its own identity (User-Agent,
# Accept*, Sec-Fetch-*) (ADR-0011), except what the user gave: a User-Agent and --header
# lines, which replace the profile's (#136).
_FORWARDED = frozenset({"referer", "if-none-match", "if-modified-since", "cookie"})

# Per-target header values, set before any other header so a user's still wins (#157).
# curl_cffi 0.17's chrome131_android (the chrome_android alias) sends sec-ch-ua-mobile: ?0
# beside an Android UA; a mobile UA sends ?1 (Client Hints). A same-named header takes the
# target's slot, so the order stays the target's.
_TARGET_HEADERS = {target: {"sec-ch-ua-mobile": "?1"}
                   for target in ("chrome_android", "chrome131_android")}

# The profile's client hints, which describe its own User-Agent: an explicit one drops them (#136)
_CLIENT_HINTS = ("sec-ch-ua", "sec-ch-ua-mobile", "sec-ch-ua-platform")

# What --browser-login's window presents of the transport's identity (#152)
_IDENTITY = ("user-agent", *_CLIENT_HINTS)
_HEAD_MAX = 64 * 1024  # the probe listener reads no more of a request head

_WRITE_ABORT = 0xFFFFFFFF  # libcurl's CURL_WRITEFUNC_ERROR: the writer stops the transfer

_MISSING = (
    "curl_cffi is required for --downloader fire-engine. "
    "Install it with: uv sync --extra fire-engine"
)


def split_proxy(proxy: str | None) -> tuple[str | None, tuple[str, str] | None]:
    """(`proxy` without user:password, (user, password) percent-decoded, or None). The
    authority is read as curl reads it: an optional scheme://, then up to the first /, ?
    or #. The credentials go to curl as options (curl_cffi proxy_auth), so they are never
    inside a URL its error messages quote."""
    if not proxy:
        return proxy, None
    head, sep, rest = proxy.partition("://")
    if not sep:  # curl takes a bare user:password@host:port as http
        head, rest = "", proxy
    end = min((i for i in map(rest.find, "/?#") if i >= 0), default=len(rest))
    userinfo, at, host = rest[:end].rpartition("@")
    if not at:
        return proxy, None
    url = head + sep + host + rest[end:]
    if not userinfo:
        return url, None
    user, _, password = userinfo.partition(":")
    return url, (unquote(user), unquote(password))


def _head(curl) -> tuple[int, dict[str, str]]:
    """The status, Content-Type and Content-Length curl has read (CURLINFO): the headers a
    writer can see mid-transfer, which `stop` (Fetcher.get) decides on."""
    from curl_cffi import CurlInfo  # loaded: a session is running this transfer
    ctype = curl.getinfo(CurlInfo.CONTENT_TYPE)
    length = curl.getinfo(CurlInfo.CONTENT_LENGTH_DOWNLOAD_T)
    head = {}
    if ctype:
        head["content-type"] = ctype.decode("latin-1") if isinstance(ctype, bytes) else ctype
    if length >= 0:
        head["content-length"] = str(length)
    return curl.getinfo(CurlInfo.RESPONSE_CODE), head


def _take_one_head(lsock, got: dict) -> None:
    """The probe listener: what came of one request's head into got["head"], answered 204,
    or the socket's error into got["error"], for the caller to fail loud with; never
    logged."""
    try:
        conn, _ = lsock.accept()
        with conn:
            conn.settimeout(lsock.gettimeout())
            head = b""
            while b"\r\n\r\n" not in head and len(head) < _HEAD_MAX:
                chunk = conn.recv(_HEAD_MAX)
                if not chunk:
                    break
                head += chunk
            got["head"] = head
            conn.sendall(b"HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n")
    except OSError as exc:
        got["error"] = exc


def _probe_failed(exc: Exception) -> RuntimeError:
    """The one-line error of a probe that could not listen or send (exit 1 at the CLI)."""
    return RuntimeError(f"fire-engine: the identity probe on 127.0.0.1 failed: "
                        f"{type(exc).__name__}: {exc}")


class _SetCookies:
    """curl_cffi's response headers as http.cookiejar reads them (get_all): every line of a
    name, repeated ones apart, as its latin-1 wire bytes, the jar's byte model (curl_cffi
    decodes them as UTF-8 when they all are)."""

    def __init__(self, headers):
        self._headers = headers

    def get_all(self, name, default=None):
        name = name.lower().encode("latin-1")
        return [v.decode("latin-1") for k, v in self._headers.raw
                if k.lower() == name and v is not None] or default


class CurlCffiMissing(RuntimeError):
    """curl_cffi is not installed: raised by the first session, wherever it opens."""


def _default_session_factory(impersonate: str, timeout: float):
    try:
        from curl_cffi import CurlHttpVersion, CurlOpt
        from curl_cffi import requests as cffi_requests
    except ImportError as exc:
        raise CurlCffiMissing(_MISSING) from exc
    # discard_cookies: curl_cffi keeps no cookie, so each request starts curl's engine empty
    # and, with no redirect followed, every Cookie on the wire is the run's jar's (#152)
    return cffi_requests.Session(impersonate=impersonate, discard_cookies=True, curl_options={
        # HTTP/2 over TLS only: on http:// a browser never offers curl's h2c upgrade (#156)
        CurlOpt.HTTP_VERSION: CurlHttpVersion.V2TLS,
        CurlOpt.HTTP_CONTENT_DECODING: 0,  # the raw body: Fetcher.get decodes it, bounded
        # the stdlib socket timeout: to connect, then with nothing received. libcurl counts
        # bytes in 1 s rate records, so one reaches its check up to a second late: the
        # extra second keeps a body still arriving from aborting (#154)
        CurlOpt.CONNECTTIMEOUT_MS: int(timeout * 1000),
        CurlOpt.LOW_SPEED_LIMIT: 1, CurlOpt.LOW_SPEED_TIME: math.ceil(timeout) + 1})


class CurlCffiFetcher(Fetcher):
    """Fetcher whose wire call uses curl_cffi with a browser fingerprint.

    ``proxy`` is a single proxy URL applied to every request (no rotation in
    this slice). ``impersonate`` is a curl_cffi profile (e.g. ``"chrome124"``).
    ``session_factory`` is injectable for tests; the default imports curl_cffi.
    """

    def __init__(self, policy, *, proxy: str | None = None,
                 impersonate: str = "chrome", user_agent: str | None = None,
                 session_factory=None, **kw):
        super().__init__(policy, **kw)
        self._user_agent = user_agent
        self._proxy, self._proxy_auth = split_proxy(proxy)
        self._impersonate = impersonate
        self._session_factory = session_factory or _default_session_factory

    def _session(self):
        session = getattr(self._local, "cffi", None)
        if session is None:
            session = self._local.cffi = self._session_factory(self._impersonate,
                                                               self.policy.timeout)
        return session

    def _curl_headers(self, headers) -> dict:
        """The header lines curl gets for a request whose httrack headers are `headers`;
        a None value drops the profile's line of that name."""
        # each layer replaces a same-named header of the one before; the user's --header last
        pairs = merge_headers(_TARGET_HEADERS.get(self._impersonate, {}).items(),
                              [(k, v) for k, v in headers if k.lower() in _FORWARDED])
        if self._user_agent is not None:  # "" sends none, as curl -H 'User-Agent:' (#183)
            pairs = merge_headers(pairs, [("User-Agent", self._user_agent or None),
                                          # None: curl_cffi drops the profile's line
                                          *((hint, None) for hint in _CLIENT_HINTS)])
        return dict(merge_headers(pairs, self.policy.headers))

    def probe_identity(self) -> dict[str, str]:
        """The User-Agent and sec-ch-ua* hints this transport's requests carry (lowercase
        names; one it does not send is absent), for the --browser-login window (#152). No
        impersonate target exposes its User-Agent, so one request goes, in a fresh session of
        the same target and through no proxy (the environment's neither), to a throwaway
        listener on 127.0.0.1, which keeps the request's headers in memory alone."""
        got = {}
        try:
            lsock = socket.create_server(("127.0.0.1", 0))
        except OSError as exc:
            raise _probe_failed(exc) from None
        with lsock:
            lsock.settimeout(self.policy.timeout)
            listener = threading.Thread(target=_take_one_head, args=(lsock, got), daemon=True)
            listener.start()
            session = self._session_factory(self._impersonate, self.policy.timeout)
            try:
                session.request("GET", f"http://127.0.0.1:{lsock.getsockname()[1]}/",
                                headers=self._curl_headers(()), proxies={"all": ""},
                                timeout=None, allow_redirects=False)
            except Exception as exc:
                raise _probe_failed(exc) from None
            finally:
                session.close()
            listener.join()
        head = got.get("head", b"")
        if b"\r\n\r\n" not in head:  # cut short, too long, or never sent: no identity
            cause = got.get("error") or "the request head was incomplete"
            raise RuntimeError("fire-engine: the identity probe on 127.0.0.1 got no whole "
                               f"request ({cause})")
        lines = head.split(b"\r\n\r\n", 1)[0].decode("latin-1").split("\r\n")[1:]
        sent = {name.strip().lower(): value.strip()
                for name, sep, value in (line.partition(":") for line in lines) if sep}
        if not sent.get("user-agent"):  # a window always sends one: never Chromium's instead
            raise RuntimeError("fire-engine: the identity probe recorded no User-Agent")
        return {name: sent[name] for name in _IDENTITY if name in sent}

    def _request(self, key, parts, target, headers, stop=None):
        self._acquire(conn=True)  # connection-rate pacing, as the stdlib path does
        # Rebuild the URL from the IDNA host (no userinfo), as the stdlib path puts on the
        # wire, so curl targets exactly what the scope/robots checks validated.
        netloc = wire_host(parts)  # the port included; ValueError on a host the checks reject
        url = urlunsplit((parts.scheme, netloc, parts.path, parts.query, ""))
        req_headers = self._curl_headers(headers)
        proxies = ({"http": self._proxy, "https": self._proxy}
                   if self._proxy else None)
        session = self._session()  # outside the try: a missing curl_cffi is no transport error
        chunks, size, stopped = [], 0, None  # stopped: the (status, headers) `stop` took

        def write(chunk):  # curl's writer, in this thread: it paces and bounds the transfer
            nonlocal size, stopped
            if stop is not None and stopped is None:  # the first chunk: the headers are in
                head = _head(session.curl)
                stopped = head if stop(*head) else False
                if stopped:  # HTTrack -%s drops the connection: the body is never read
                    return _WRITE_ABORT
            size += len(chunk)
            if size > MAX_BODY_BYTES:
                return _WRITE_ABORT
            chunks.append(chunk)
            self._charge_bandwidth(len(chunk))
            return len(chunk)

        try:
            # timeout=None: the session's curl_options set the stdlib-like timeouts
            resp = session.request("GET", url, headers=req_headers, proxies=proxies,
                                   proxy_auth=self._proxy_auth, timeout=None,
                                   allow_redirects=False, content_callback=write)
        except Exception as exc:  # curl transport error -> inherited retry path
            partial = getattr(exc, "response", None)  # curl_cffi's: what came, headers too
            # status 0: only a proxy answered (CONNECT), and its headers are no site's
            if partial is not None and partial.status_code:
                self._take_cookies(parts, target, _SetCookies(partial.headers))
            if stopped:
                return (*stopped, None)
            if size > MAX_BODY_BYTES:
                raise ValueError("body too large") from None
            msg = f"curl_cffi: {type(exc).__name__}: {exc}"
            if self._proxy:  # curl quotes a proxy URL it cannot use (credentials are not in it)
                msg = msg.replace(self._proxy, redact_url(self._proxy))
            raise OSError(msg) from exc
        self._take_cookies(parts, target, _SetCookies(resp.headers))
        hdrs = {k.lower(): v for k, v in resp.headers.items()}
        if stop is not None and stopped is None and stop(resp.status_code, hdrs):
            return resp.status_code, hdrs, None  # no chunk came: asked once it ended
        return resp.status_code, hdrs, b"".join(chunks)
