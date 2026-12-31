import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "chatgpt_ips.py"


def convert(prefixes: list[dict[str, str]]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT)],
        input=json.dumps({"prefixes": prefixes}),
        text=True,
        capture_output=True,
        check=False,
    )


def test_connector_ranges() -> None:
    result = convert(
        [
            {"ipv4Prefix": "100.31.168.162/32"},
            {"ipv6Prefix": "2001:db8::/32"},
            {"ipv4Prefix": "104.192.219.204/30"},
            {"ipv4Prefix": "100.31.168.162/32"},
        ]
    )
    assert result.returncode == 0
    assert json.loads(result.stdout) == ["100.31.168.162/32", "104.192.219.204/30"]


@pytest.mark.parametrize(
    "prefixes",
    [
        [],
        [{"ipv6Prefix": "2001:db8::/32"}],
        [{"ipv4Prefix": "0.0.0.0/0"}],
        [{"ipv4Prefix": "10.0.0.0/8"}],
        [{"ipv4Prefix": "100.31.168.162/32"}, {"ipv4Prefix": "invalid"}],
    ],
)
def test_bad_feed_stops_deployment(prefixes: list[dict[str, str]]) -> None:
    result = convert(prefixes)
    assert result.returncode != 0
    assert not result.stdout
