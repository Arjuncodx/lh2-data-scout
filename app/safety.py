"""One gate for all web traffic: it refuses private and internal addresses.

The browser and the HTTP client both use this small local proxy. The proxy looks up the real IP
address itself, checks it, and connects to that same address. So a redirect, a link inside a page
or a domain that changes its address halfway cannot reach anything internal.
"""

import asyncio
import contextlib
import ipaddress
import socket
from typing import Self
from urllib.parse import urlsplit

ALLOWED_PORTS = {80, 443}
CONNECT_SECONDS = 15
MAX_CONNECTION_BYTES = 60_000_000
MAX_UPLOAD_BYTES = 5_000_000  # Reading pages needs very little of this.
UNREACHABLE = "Site Unreachable"
# These IPv6 ranges can carry a hidden IPv4 address inside them.
IPV4_CARRIERS = [ipaddress.ip_network(net) for net in ("64:ff9b::/96", "2002::/16", "2001::/32")]


class Refused(Exception):
    """The address is not on the public internet."""


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if ip.version == 6:
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif any(ip in network for network in IPV4_CARRIERS):
            return False
    return ip.is_global and not ip.is_multicast


async def resolve(host: str, port: int) -> list[str]:
    """Returns the public IP addresses of a host. One private address is enough to refuse it."""
    if port not in ALLOWED_PORTS:
        raise Refused(f"port {port}")
    loop = asyncio.get_running_loop()
    found = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses = list(dict.fromkeys(entry[4][0] for entry in found))
    if not addresses or not all(is_public(address) for address in addresses):
        raise Refused(host)
    return addresses


class SafeProxy:
    """Use as `async with SafeProxy() as proxy`, then send traffic to `proxy.url`."""

    async def __aenter__(self) -> Self:
        self.refused: list[str] = []
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{self._server.sockets[0].getsockname()[1]}"
        return self

    async def __aexit__(self, *_) -> None:
        self._server.close()

    async def _serve(self, client_in: asyncio.StreamReader, client_out: asyncio.StreamWriter):
        site_out = None
        try:
            head = await asyncio.wait_for(client_in.readuntil(b"\r\n\r\n"), CONNECT_SECONDS)
            host, port, first_bytes = parse_head(head)
            site_in, site_out = await self._connect(host, port)
            if first_bytes:
                site_out.write(first_bytes)
            else:
                client_out.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            copies = [
                asyncio.create_task(copy(client_in, site_out, MAX_UPLOAD_BYTES)),
                asyncio.create_task(copy(site_in, client_out, MAX_CONNECTION_BYTES)),
            ]
            _, unfinished = await asyncio.wait(copies, return_when=asyncio.FIRST_COMPLETED)
            for task in unfinished:
                task.cancel()
            await asyncio.gather(*copies, return_exceptions=True)
        except Refused as reason:
            self.refused.append(str(reason))
            client_out.write(b"HTTP/1.1 403 Refused\r\nContent-Length: 0\r\n\r\n")
        except (OSError, ValueError, TimeoutError, asyncio.IncompleteReadError):
            client_out.write(f"HTTP/1.1 502 {UNREACHABLE}\r\nContent-Length: 0\r\n\r\n".encode())
        finally:
            for writer in (site_out, client_out):
                if writer:
                    with contextlib.suppress(OSError):
                        writer.close()

    async def _connect(self, host: str, port: int):
        problem: Exception = OSError("no address")
        for address in await resolve(host, port):
            try:
                return await asyncio.wait_for(
                    asyncio.open_connection(address, port), CONNECT_SECONDS
                )
            except (OSError, TimeoutError) as error:
                problem = error
        raise problem


def parse_head(head: bytes) -> tuple[str, int, bytes]:
    """Reads a proxy request. Returns the host, the port and what to send on (nothing for HTTPS)."""
    first, *headers = head.decode("latin-1").split("\r\n")
    method, target, version = first.split(" ")
    if method == "CONNECT":
        parts = urlsplit(f"//{target}")
        return parts.hostname or "", parts.port or 443, b""
    parts = urlsplit(target)
    if parts.scheme != "http" or not parts.hostname:
        raise ValueError("not a plain web request")
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    kept = [
        line
        for line in headers
        if line and line.split(":")[0].lower() not in ("connection", "proxy-connection")
    ]
    # One request per connection, so every request passes through the check above.
    lines = [f"{method} {path} {version}", *kept, "Connection: close", "", ""]
    return parts.hostname, parts.port or 80, "\r\n".join(lines).encode("latin-1")


async def copy(
    source: asyncio.StreamReader, target: asyncio.StreamWriter, limit: float = float("inf")
) -> None:
    """Stops at the limit, so an endless answer cannot fill the memory, whatever its header says."""
    with contextlib.suppress(OSError):
        while limit > 0 and (data := await source.read(65536)):
            limit -= len(data)
            target.write(data)
            await target.drain()
