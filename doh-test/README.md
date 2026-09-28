# DoH test

## JSON endpoint test

```bash
python3 doh_json_test.py https://dnshole -q example.com
python3 doh_json_test.py https://dnshole/query -q example.com
python3 doh_json_test.py https://cloudflare-dns.com/dns-query -q example.com
python3 doh_json_test.py https://dnshole/query -q example.com --proxy http://squid.example:3128
```

The JSON tester requires an HTTPS endpoint and preserves its supplied path (including
the root path or a trailing slash). It adds `name` and `type=A` query parameters,
preserves other existing parameters, and requests `application/dns-json`.
The endpoint must support the Google/Cloudflare-style DNS JSON API; ordinary
wire-format DoH support alone is insufficient. Responses may use
`application/dns-json` or `application/json`.

`-q` defaults to `example.com`. `--timeout` defaults to 15 seconds. Connections are
direct unless `--proxy` is supplied; environment proxy settings are ignored.
The tester prints DNS status and returned records. Exit codes are 0 for NOERROR
(including empty answers), 1 for request/response or DNS errors, and 2 for argument
errors. Keep `doh_test.py` alongside it for shared hostname validation.

A standalone DNS-over-HTTPS endpoint tester using only the Python 3 standard library.

## Usage

```bash
python3 doh_test.py -q example.com
python3 doh_test.py https://dns.google/dns-query -q example.com
python3 doh_test.py -q example.com --proxy http://squid.example:3128
```

The optional positional endpoint defaults to `https://dns.froth.zone/dns-query`.
`-q` selects the hostname to query for A records and defaults to `example.com`.
`--timeout` sets the socket timeout in seconds (default: 15).

Connections are direct unless `--proxy` is supplied; environment proxy settings are ignored.
The script sends a standard DNS wire-format query encoded as Base64URL, checks the HTTP
content type and DNS header/question, and prints the DNS status and answer-record count.
It does not decode individual answer records or print their IP addresses.

Exit status is 0 for a NOERROR response and 1 for network, validation, or DNS errors.
Argument errors return 2. NOERROR can still contain zero answers.

For Squid testing, compare a successful direct query with a rejected proxied query.
A CONNECT 403 indicates proxy denial; 407 indicates authentication is required.
A timeout alone does not establish that the blocklist worked. Confirm the denial in
Squid's access log and check that ordinary HTTPS traffic remains allowed.
