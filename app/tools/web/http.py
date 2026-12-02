"""HTTP GET with public-address validation and DNS pinning on every hop."""

import http.client
import ipaddress
import queue
import re
import socket
import ssl
import threading
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit


class WebError(RuntimeError):
    """A user-facing retrieval failure without remote or credential details."""


class RateLimited(WebError):
    """The remote service declined further requests for now."""


@dataclass(frozen=True)
class Response:
    url: str
    status: int
    headers: dict
    body: bytes


_DNS_SLOTS = threading.BoundedSemaphore(4)
_REDIRECTS = {301, 302, 303, 307, 308}
_DEFAULT_TYPES = frozenset({"text/html", "text/plain", "application/xhtml+xml"})
_TRANSITION_RANGES = tuple(ipaddress.ip_network(net) for net in (
    "64:ff9b::/96", "64:ff9b:1::/48", "2001::/32", "2002::/16",
))


def parsed_url(url):
    if not isinstance(url, str) or not url or len(url) > 2048:
        raise WebError("Enter a public HTTP or HTTPS URL.")
    if any(ord(char) <= 32 or ord(char) >= 127 for char in url) or "\\" in url:
        raise WebError("The URL contains unsupported characters. Use a percent-encoded URL.")
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError as error:
        raise WebError("The URL is invalid.") from error
    if parts.scheme not in {"http", "https"} or not host or parts.username is not None:
        raise WebError("Only public HTTP and HTTPS URLs without credentials are supported.")
    default_port = 443 if parts.scheme == "https" else 80
    if port is not None and port != default_port:
        raise WebError("Use the standard port for the URL scheme.")
    host = host.rstrip(".")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".home.arpa")):
        raise WebError("Local network destinations are blocked.")
    if "%" in host:
        raise WebError("Scoped or encoded host names are unsupported.")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        labels = host.split(".")
        if len(labels) < 2 or len(host) > 253 or any(
            not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
            for label in labels
        ):
            raise WebError("The public host name is invalid.") from None
    return parts, host, default_port


def _public_ip(candidate):
    try:
        address = ipaddress.ip_address(candidate)
    except ValueError as error:
        raise WebError("The destination returned an invalid IP address.") from error
    if (not address.is_global or address.is_multicast or address.is_unspecified or address.is_reserved
            or getattr(address, "scope_id", None) or getattr(address, "ipv4_mapped", None)
            or getattr(address, "is_site_local", False)
            or any(address in network for network in _TRANSITION_RANGES)):
        raise WebError("Private, local and special-use network destinations are blocked.")
    return address


def resolve(host, port, timeout):
    """Bound DNS waiting and cap workers if the OS resolver stalls."""
    if not _DNS_SLOTS.acquire(blocking=False):
        raise WebError("DNS is busy. Try again shortly.")
    result = queue.Queue(maxsize=1)

    def lookup():
        try:
            entries = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            result.put([entry[4][0] for entry in entries])
        except OSError:
            result.put([])
        finally:
            _DNS_SLOTS.release()

    worker = threading.Thread(target=lookup, daemon=True)
    try:
        worker.start()
    except RuntimeError:
        _DNS_SLOTS.release()
        raise WebError("DNS is unavailable.") from None
    try:
        return result.get(timeout=timeout)
    except queue.Empty:
        raise WebError("DNS lookup timed out.") from None


def _addresses(host, port, deadline, resolver):
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        return [_public_ip(host)]
    answers = resolver(host, port, _remaining(deadline))
    if not answers:
        raise WebError("The public host could not be resolved.")
    # A mixed set is rejected in full. Connecting uses a validated literal.
    return list(dict.fromkeys(_public_ip(answer) for answer in answers))


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise WebError("The web request timed out.")
    return remaining


def _connect_literal(address, port, timeout):
    family = socket.AF_INET6 if address.version == 6 else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout)
        sock.connect((str(address), port))
        return sock
    except BaseException:
        sock.close()
        raise


def _connection(scheme, host, port, address, timeout):
    if scheme == "https":
        connection = http.client.HTTPSConnection(host, port, timeout=timeout, context=ssl.create_default_context())
    else:
        connection = http.client.HTTPConnection(host, port, timeout=timeout)
    # Preserve the logical name for Host, SNI and certificate validation.
    connection._create_connection = lambda _target, timeout, _source=None: _connect_literal(address, port, timeout)
    return connection


def _interrupt(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except (AttributeError, OSError):
        pass


class PublicHttp:
    def __init__(self, *, resolver=resolve, connection=_connection, timeout=7, max_bytes=512 * 1024, max_redirects=3):
        if not (0 < timeout <= 30 and 0 < max_bytes <= 2 * 1024 * 1024 and 0 <= max_redirects <= 5):
            raise ValueError("Invalid HTTP resource limits.")
        self._resolver = resolver
        self._connection = connection
        self._timeout = timeout
        self._max_bytes = max_bytes
        self._max_redirects = max_redirects

    def get(self, url, *, media_types=_DEFAULT_TYPES, headers=None):
        deadline = time.monotonic() + self._timeout
        for hop in range(self._max_redirects + 1):
            parsed, host, port = parsed_url(url)
            addresses = _addresses(host, port, deadline, self._resolver)
            target = parsed.path or "/"
            if parsed.query:
                target += "?" + parsed.query
            response = self._request(url, parsed.scheme, host, port, addresses, target, deadline, media_types, headers)
            if response.status not in _REDIRECTS:
                return response
            location = response.headers.get("location", "")
            if not location or len(location) > 2048 or hop == self._max_redirects or headers:
                raise WebError("The service returned an unsupported redirect.")
            try:
                next_url = urljoin(url, location)
                next_parts, _, _ = parsed_url(next_url)
            except ValueError:
                raise WebError("The service returned an invalid redirect.") from None
            if parsed.scheme == "https" and next_parts.scheme != "https":
                raise WebError("The service redirected to an insecure destination.")
            url = next_url
        raise WebError("The service returned too many redirects.")

    def _request(self, url, scheme, host, port, addresses, target, deadline, media_types, headers):
        connection = None
        timer = None
        try:
            for address in addresses[:3]:
                connection = self._connection(scheme, host, port, address, min(2.5, _remaining(deadline)))
                try:
                    connection.connect()
                    break
                except OSError:
                    connection.close()
            else:
                raise WebError("The public service could not be reached.")
            sock = connection.sock
            timer = threading.Timer(_remaining(deadline), _interrupt, args=(sock,))
            timer.daemon = True
            timer.start()
            request_headers = {"User-Agent": "Project-SIRIUS/0.5 (local research; github.com/Lingesh-prog/Project-Sirius)",
                               "Accept-Encoding": "identity", "Accept": ", ".join(sorted(media_types))}
            request_headers.update(headers or {})
            connection.request("GET", target, headers=request_headers)
            reply = connection.getresponse()
            try:
                return self._read(url, reply, media_types, deadline)
            finally:
                reply.close()
        except (OSError, http.client.HTTPException, ValueError) as error:
            raise WebError("The public service timed out or returned an invalid response.") from error
        finally:
            if timer is not None:
                timer.cancel()
            if connection is not None:
                connection.close()

    def _read(self, url, reply, media_types, deadline):
        headers = {key.lower(): value for key, value in reply.getheaders()}
        if reply.status in _REDIRECTS:
            return Response(url, reply.status, headers, b"")
        if reply.status == 429:
            raise RateLimited("The public service is rate-limiting requests. Try again later.")
        if reply.status != 200:
            raise WebError(f"The public service returned HTTP {reply.status}.")
        kind = headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if kind not in media_types or headers.get("content-encoding", "identity").lower() != "identity":
            raise WebError("This response format is unsupported.")
        length = headers.get("content-length")
        if length is not None and (not length.isascii() or not length.isdecimal()
                                   or len(length) > 10 or int(length) > self._max_bytes):
            raise WebError("The public response exceeds the size limit.")
        body = bytearray()
        while len(body) <= self._max_bytes:
            _remaining(deadline)
            chunk = reply.read1(min(8192, self._max_bytes + 1 - len(body)))
            if not chunk:
                return Response(url, reply.status, headers, bytes(body))
            body.extend(chunk)
        raise WebError("The public response exceeds the size limit.")
