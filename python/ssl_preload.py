"""Best-effort OpenSSL preload for the Microsoft ODBC driver (macOS).

The driver locates libssl by bare name when TLS starts. In processes whose
loader search path does not include Homebrew's OpenSSL, that lookup fails
with "OpenSSL library could not be loaded", even though the library exists
on disk. Preloading libcrypto/libssl by absolute path once per process
makes the driver's lookup reuse the already-loaded image, independent of
DYLD_* variables (which macOS may strip) and of rpaths.

Never raises and never prints: safe to call before any pyodbc connect.
"""
import ctypes
import os
import sys

_CANDIDATE_LIB_DIRS = (
    "/opt/homebrew/opt/openssl@3/lib",  # Apple Silicon Homebrew
    "/usr/local/opt/openssl@3/lib",  # Intel Homebrew
    "/opt/homebrew/lib",
    "/usr/local/lib",
)

_RESULT = None


def _default_candidates():
    names = []
    for directory in _CANDIDATE_LIB_DIRS:
        names.append(os.path.join(directory, "libcrypto.3.dylib"))
        names.append(os.path.join(directory, "libssl.3.dylib"))
    names.append("libcrypto.3.dylib")
    names.append("libssl.3.dylib")
    return names


def _load_first(names, mode):
    for name in names:
        try:
            return ctypes.CDLL(name, mode=mode)
        except OSError:
            continue
    return None


def ensure_driver_ssl(candidates=None) -> bool:
    """Preload libssl so the ODBC driver reuses it. Returns True on success.

    ``candidates`` overrides the search list (used by tests); pass [] to
    force a negative result. The outcome is cached per process.
    """
    global _RESULT
    if _RESULT is not None:
        return _RESULT
    if sys.platform != "darwin":
        _RESULT = False
        return _RESULT
    mode = getattr(ctypes, "RTLD_GLOBAL", 8)
    names = list(candidates) if candidates is not None else _default_candidates()
    crypto_names = [n for n in names if os.path.basename(n).startswith("libcrypto")]
    ssl_names = [n for n in names if os.path.basename(n).startswith("libssl")]
    _load_first(crypto_names, mode)
    loaded_ssl = _load_first(ssl_names, mode)
    if loaded_ssl is None:
        _RESULT = False
        return _RESULT
    # The driver's versioned lookup must resolve to the preloaded image.
    try:
        probe = ctypes.CDLL("libssl.3.dylib", mode=mode)
    except OSError:
        try:
            probe = ctypes.CDLL("libssl.dylib", mode=mode)
        except OSError:
            _RESULT = False
            return _RESULT
    _RESULT = probe._handle == loaded_ssl._handle
    return _RESULT
