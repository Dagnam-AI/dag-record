"""One made-up payload, as base64 and as data URLs, for the media tests."""

from __future__ import annotations

import base64

RAW = b"payload " * 64
B64 = base64.b64encode(RAW).decode("ascii")
MARK = B64[:40]
PICTURE = "data:image/png;base64," + B64
SOUND = "data:audio/wav;base64," + B64
VIDEO = "data:video/mp4;base64," + B64
PDF = "data:application/pdf;base64," + B64
