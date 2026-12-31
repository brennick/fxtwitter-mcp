"""Convert OpenAI's ChatGPT connector feed to Azure IPv4 ingress ranges."""

import json
import sys
from ipaddress import IPv4Network


def connector_ranges(prefixes: list[dict[str, str]]) -> list[str]:
    ranges = []
    for entry in prefixes:
        if "ipv6Prefix" in entry and "ipv4Prefix" not in entry:
            continue
        network = IPv4Network(entry["ipv4Prefix"])
        if not network.is_global or network.is_multicast or network.prefixlen == 0:
            raise ValueError(f"Expected a public IPv4 range, got {network}")
        ranges.append(str(network))
    if not ranges:
        raise ValueError("No IPv4 ranges in the ChatGPT connector feed")
    return list(dict.fromkeys(ranges))


if __name__ == "__main__":
    print(json.dumps(connector_ranges(json.load(sys.stdin)["prefixes"])))
