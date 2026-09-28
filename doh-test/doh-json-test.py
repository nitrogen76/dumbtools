#!/usr/bin/env python3
"""Test a DNS JSON HTTPS endpoint with an A-record query (standard library only)."""

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

from doh_test import make_query


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("endpoint", help="HTTPS endpoint, with or without a path")
    parser.add_argument("-q", "--query", default="example.com",
                        help="hostname to query for A records (default: %(default)s)")
    parser.add_argument("--proxy", help="explicit proxy URL, e.g. http://localhost:3128")
    parser.add_argument("--timeout", type=float, default=15, help="socket timeout in seconds")
    args = parser.parse_args()
    try:
        endpoint = urllib.parse.urlsplit(args.endpoint)
        if endpoint.scheme != "https" or not endpoint.hostname or endpoint.fragment:
            raise ValueError("endpoint must be an HTTPS URL without a fragment")
        if args.timeout <= 0:
            raise ValueError("timeout must be positive")
        make_query(args.query)  # Reuse the wire tester's hostname validation.
    except (ValueError, UnicodeError) as exc:
        parser.error(str(exc))

    params = [(k, v) for k, v in urllib.parse.parse_qsl(endpoint.query, keep_blank_values=True)
              if k not in {"name", "type"}]
    params.extend([("name", args.query.rstrip(".").encode("idna").decode()), ("type", "A")])
    url = urllib.parse.urlunsplit(endpoint._replace(query=urllib.parse.urlencode(params)))
    proxies = {"https": args.proxy} if args.proxy else {}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler(proxies))
    request = urllib.request.Request(url, headers={"Accept": "application/dns-json"})
    try:
        with opener.open(request, timeout=args.timeout) as response:
            content_type = response.headers.get_content_type()
            if response.status != 200 or content_type not in {"application/dns-json", "application/json"}:
                raise ValueError(f"HTTP {response.status}, content type {content_type}; expected JSON")
            result = json.load(response)
        if not isinstance(result, dict) or type(result.get("Status")) is not int:
            raise ValueError("JSON response is missing an integer DNS Status")
        answers = result.get("Answer", [])
        if not isinstance(answers, list) or any(not isinstance(item, dict) for item in answers):
            raise ValueError("JSON Answer must be a list of records")
        rcode = result["Status"]
        status = {0: "NOERROR", 1: "FORMERR", 2: "SERVFAIL", 3: "NXDOMAIN",
                  4: "NOTIMP", 5: "REFUSED"}.get(rcode, str(rcode))
        print(f"DNS JSON responded | {args.query} A | DNS: {status} | Answer records: {len(answers)}")
        for record in answers:
            print(f"  {record.get('name', '?')} type={record.get('type', '?')} "
                  f"TTL={record.get('TTL', '?')} {record.get('data', '')}")
        return 0 if rcode == 0 else 1
    except (urllib.error.URLError, OSError, ValueError) as exc:
        print(f"FAIL | {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
