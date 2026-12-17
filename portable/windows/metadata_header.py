"""One-byte checks for the hosted publisher review using the installed transport."""
import re
import time

from diagnostics import Fault, classify
from transport import version_of


def _sample(web, url, stop, size, validator, magic):
    reply = web.open(url, {"Range": "bytes=0-0"}, stop)
    try:
        if reply.status == 206:
            span = re.fullmatch(r"bytes 0-0/([0-9]+)", reply.headers.get("Content-Range", ""))
            count = int(span[1]) if span else 0
        else:
            count = int(reply.headers.get("Content-Length", "0"))
        if (count <= 0 or (size and count != size) or
                (validator and version_of(reply.headers, validator) != validator)):
            raise Fault("source_changed")
        try:
            data = reply.read(1)
        except web.urllib3.exceptions.SSLError:
            raise Fault("tls") from None
        except web.urllib3.exceptions.TimeoutError:
            raise Fault("network_timeout") from None
        except web.urllib3.exceptions.ProtocolError:
            raise Fault("disconnected") from None
        if not data or (magic and data != magic):
            raise Fault("source_invalid")
        return reply.status
    finally:
        web.close(reply)


def check_header(web, url, stop, deadline, retries, size=None, validator=None, magic=None):
    """Retry only this request. Never re-select the release or reset its time budget."""
    for attempt in range(3):
        stop()
        try:
            result = _sample(web, url, stop, size, validator, magic)
            stop()
            return result
        except Exception as exc:
            error = classify(exc)
            delay = max(2 ** (attempt + 1), error.retry_after or 0)
            if (attempt == 2 or not error.retryable or delay > 60 or
                    time.monotonic() + delay >= deadline):
                raise
            retries.append({"code": error.code, "wait_seconds": delay})
            time.sleep(delay)
