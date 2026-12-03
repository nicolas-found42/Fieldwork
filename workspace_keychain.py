"""Generic-password items in the macOS login Keychain, with no interaction."""

import ctypes

_SERVICE = b"com.found42.fieldwork.workspace"
_ITEM_NOT_FOUND = -25300
_SECURITY = "/System/Library/Frameworks/Security.framework/Security"


class KeychainError(ValueError):
    pass


class WorkspaceKeychain:
    def __init__(self, keychain=None):
        self.keychain = keychain
        security = ctypes.CDLL(_SECURITY)
        handle = ctypes.c_void_p
        length = ctypes.c_uint32
        boolean = ctypes.c_ubyte
        self._get_interactions = self._bind(
            security, "SecKeychainGetUserInteractionAllowed", ctypes.POINTER(boolean)
        )
        self._set_interactions = self._bind(
            security, "SecKeychainSetUserInteractionAllowed", boolean
        )
        self._find = self._bind(
            security,
            "SecKeychainFindGenericPassword",
            handle,
            length,
            ctypes.c_char_p,
            length,
            ctypes.c_char_p,
            ctypes.POINTER(length),
            ctypes.POINTER(handle),
            handle,
        )
        self._add = self._bind(
            security,
            "SecKeychainAddGenericPassword",
            handle,
            length,
            ctypes.c_char_p,
            length,
            ctypes.c_char_p,
            length,
            ctypes.c_char_p,
            handle,
        )
        self._free = self._bind(security, "SecKeychainItemFreeContent", handle, handle)

    @staticmethod
    def _bind(library, name, *params):
        function = getattr(library, name)
        function.argtypes = params
        function.restype = ctypes.c_int32
        return function

    def _call(self, operation, *args):
        current = ctypes.c_ubyte()
        if self._get_interactions(ctypes.byref(current)) or self._set_interactions(0):
            raise KeychainError(
                "Fieldwork could not use macOS Keychain without user interaction."
            )
        try:
            return operation(self.keychain, len(_SERVICE), _SERVICE, *args)
        finally:
            self._set_interactions(current)

    def get(self, account):
        size = ctypes.c_uint32()
        content = ctypes.c_void_p()
        status = self._call(
            self._find,
            len(account),
            account,
            ctypes.byref(size),
            ctypes.byref(content),
            None,
        )
        if status == _ITEM_NOT_FOUND:
            return None
        if status:
            raise KeychainError(
                f"Fieldwork could not read the workspace key from Keychain ({status})."
            )
        try:
            return ctypes.string_at(content, size.value)
        finally:
            self._free(None, content)

    def add(self, account, password):
        status = self._call(
            self._add, len(account), account, len(password), password, None
        )
        if status:
            raise KeychainError(
                f"Fieldwork could not save the workspace key in Keychain ({status})."
            )
