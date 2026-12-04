"""One-request HTTP worker. Credentials arrive on stdin, never in argv."""

import json
import sys

from . import http_client


def main() -> None:
    try:
        request = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        value = http_client.get_json(
            request["url"], request.get("headers") or {},
            timeout=float(request.get("timeout", http_client.TIMEOUT_SECONDS)),
            max_bytes=int(request.get("max_bytes", http_client.MAX_RESPONSE_BYTES)),
            transport=http_client.default_transport,
        )
        result = {"ok": True, "value": value}
    except http_client.HttpError as error:
        result = {"ok": False, "code": error.code, "status": error.status}
    except Exception:
        result = {"ok": False, "code": "runner_failed", "status": None}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False,
                                       separators=(",", ":")).encode("utf-8"))
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
