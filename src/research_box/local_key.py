"""Windows current-user protection for local AutoCheck API keys."""
import base64
import ctypes
import sys


class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def _dpapi(data, scope, *, decrypt):
    if sys.platform != "win32":
        raise OSError("Windows DPAPI unavailable")
    # Bind the protected value to the model and endpoint. Never prompt in a service.
    source = ctypes.create_string_buffer(data)
    extra = ctypes.create_string_buffer(scope)
    incoming = _Blob(len(data), ctypes.addressof(source))
    entropy = _Blob(len(scope), ctypes.addressof(extra))
    result = _Blob()
    dll = ctypes.windll.crypt32
    transform = dll.CryptUnprotectData if decrypt else dll.CryptProtectData
    no_ui = 1  # CRYPTPROTECT_UI_FORBIDDEN, current user only
    try:
        if not transform(ctypes.byref(incoming), None, ctypes.byref(entropy), None, None,
                         no_ui, ctypes.byref(result)):
            raise OSError("Local key protection failed")
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.memset(source, 0, len(data))
        if result.data:
            ctypes.memset(result.data, 0, result.size)
            ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(result.data))


def protect(key, scope):
    return base64.b64encode(_dpapi(key.encode("ascii"), scope, decrypt=False)).decode("ascii")


def reveal(ciphertext, scope):
    return _dpapi(base64.b64decode(ciphertext, validate=True), scope, decrypt=True).decode("ascii")
