"""Exercise the synthetic checkout path using Flagsmith's anonymous SDK endpoint."""

import argparse
import json
from urllib.request import Request, build_opener, ProxyHandler

FLAG = "expedited_checkout"


def checkout(flags):
    target = next(flag for flag in flags if flag["feature"]["name"] == FLAG)
    if target["enabled"]:
        return {"checkout": "failed", "path": "expedited", "reason": "synthetic gateway timeout"}
    return {"checkout": "passed", "path": "standard", "reason": "synthetic order accepted"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", required=True)
    args = parser.parse_args()
    endpoint = "http://127.0.0.1:18984/api/v1/flags/"
    request = Request(endpoint, headers={"X-Environment-Key": args.environment})
    with build_opener(ProxyHandler({})).open(request, timeout=10) as response:
        result = checkout(json.load(response))
    print(json.dumps(result, separators=(",", ":")))
    return 1 if result["checkout"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
