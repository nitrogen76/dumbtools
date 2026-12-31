#!/usr/bin/env python3
"""Send an A-record query to a DNS-over-HTTPS endpoint (standard library only)."""

import argparse
import base64
import struct
import sys
import urllib.error
import urllib.parse
import urllib.request


def make_query(domain):
    labels = domain.rstrip(".").encode("idna").split(b".")
    if any(not 1 <= len(label) <= 63 for label in labels):
        raise ValueError("DNS labels must contain 1–63 bytes")
    name = b"".join(bytes([len(label)]) + label for label in labels) + b"\0"
    if len(name) > 255:
        raise ValueError("Domain name is too long")
    return struct.pack("!6H", 0, 0x0100, 1, 0, 0, 0) + name + struct.pack("!2H", 1, 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("endpoint", nargs="?", default="https://dns.froth.zone/dns-query",
                        help="DoH URL (default: %(default)s)")
    parser.add_argument("-q", "--query", default="example.com",
                        help="hostname to query for A records (default: %(default)s)")
    parser.add_argument("--proxy", help="explicit proxy URL, e.g. http://localhost:3128")
    parser.add_argument("--timeout", type=float, default=15, help="socket timeout in seconds")
    args = parser.parse_args()
    endpoint = urllib.parse.urlsplit(args.endpoint)
    if endpoint.scheme != "https" or not endpoint.hostname or endpoint.fragment:
        parser.error("endpoint must be an HTTPS URL without a fragment")
    if args.timeout <= 0:
        parser.error("timeout must be positive")
    try:
        wire = make_query(args.query)
    except (ValueError, UnicodeError) as exc:
        parser.error(str(exc))
    params = [(k, v) for k, v in urllib.parse.parse_qsl(endpoint.query, keep_blank_values=True)
              if k != "dns"]
    params.append(("dns", base64.urlsafe_b64encode(wire).decode().rstrip("=")))
    url = urllib.parse.urlunsplit(endpoint._replace(query=urllib.parse.urlencode(params)))
    # Direct by default, ignoring environment proxy settings.
    proxies = {"https": args.proxy} if args.proxy else {}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler(proxies))
    request = urllib.request.Request(url, headers={"Accept": "application/dns-message"})
    try:
        with opener.open(request, timeout=args.timeout) as response:
            body = response.read(65536)
            content_type = response.headers.get_content_type()
            if response.status != 200 or content_type != "application/dns-message":
                raise ValueError(f"HTTP {response.status}, content type {content_type}; expected a DNS response")
        if len(body) < 12:
            raise ValueError("Truncated DNS header")
        ident, flags, questions, answers, _, _ = struct.unpack("!6H", body[:12])
        if ident != 0 or not flags & 0x8000 or flags & 0x7800:
            raise ValueError("Unexpected DNS response header")
        if flags & 0x0200:
            raise ValueError("DNS response is truncated")
        # This query's question must be echoed in the response.
        if questions != 1 or body[12:len(wire)] != wire[12:]:
            raise ValueError("DNS response question does not match the query")
        rcode = flags & 15
        status = {0: "NOERROR", 1: "FORMERR", 2: "SERVFAIL", 3: "NXDOMAIN",
                  4: "NOTIMP", 5: "REFUSED"}.get(rcode, str(rcode))
        print(f"DoH responded | {args.query} A | DNS: {status} | Answer records: {answers}")
        return 0 if rcode == 0 else 1
    except (urllib.error.URLError, OSError, ValueError) as exc:
        print(f"FAIL | {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
