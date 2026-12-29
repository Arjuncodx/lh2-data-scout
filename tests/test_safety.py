import httpx
import pytest

from app import safety


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.1.2.3",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "::1",
        "fe80::1%eth0",
        "fd00::1",
        "::ffff:10.0.0.1",
        "64:ff9b::a00:1",
        "2002:a00:1::",
    ],
)
def test_internal_addresses_are_not_public(address):
    assert not safety.is_public(address)


@pytest.mark.parametrize("address", ["8.8.8.8", "2606:4700::1111", "::ffff:8.8.8.8"])
def test_normal_addresses_are_public(address):
    assert safety.is_public(address)


async def test_one_internal_address_among_public_ones_is_enough_to_refuse(monkeypatch):
    class Loop:
        async def getaddrinfo(self, host, port, type):
            return [(0, 0, 0, "", (ip, port)) for ip in ("8.8.8.8", "10.0.0.1")]

    monkeypatch.setattr(safety.asyncio, "get_running_loop", Loop)
    with pytest.raises(safety.Refused):
        await safety.resolve("tricky.example", 443)


@pytest.mark.parametrize(
    "target",
    ["http://169.254.169.254/latest", "http://2130706433/", "http://localhost/", "http://[::1]/"],
)
async def test_a_redirect_to_an_internal_address_is_refused(test_site, target):
    test_site["start.test/"] = (302, {"Location": target}, "")
    async with (
        safety.SafeProxy() as proxy,
        httpx.AsyncClient(proxy=proxy.url, trust_env=False) as client,
    ):
        answer = await client.get("http://start.test/", follow_redirects=True)
    # 502 means that this system could not even look up the unusual spelling.
    assert answer.status_code in (403, 502)


async def test_other_ports_are_refused(test_site):
    async with (
        safety.SafeProxy() as proxy,
        httpx.AsyncClient(proxy=proxy.url, trust_env=False) as client,
    ):
        assert (await client.get("http://start.test:5432/")).status_code == 403
