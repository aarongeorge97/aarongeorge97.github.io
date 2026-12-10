"""injection_guard: a tripwire and a fence for prompt injection in content an agent reads."""
from .detect import BLOCK_AT, WARN_AT, Finding, Report, normalise, scan
from .wrap import Wrapped, sanitize, wrap_untrusted

__all__ = ["scan", "normalise", "Report", "Finding", "wrap_untrusted", "sanitize", "Wrapped", "BLOCK_AT", "WARN_AT"]
__version__ = "0.1.2"
