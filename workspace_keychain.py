"""Generic-password items in the macOS login Keychain, with no interaction."""

import ctypes
import threading

_SERVICE = b"com.found42.fieldwork.workspace"
_ITEM_NOT_FOUND = -25300
_SECURITY = "/System/Library/Frameworks/Security.framework/Security"
_CORE_FOUNDATION = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
_INTERACTION_LOCK = threading.Lock()


class KeychainError(ValueError):
    pass


class WorkspaceKeychain:
    def __init__(self, keychain=None, *, service=_SERVICE):
        self.keychain = keychain
        self.service = service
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
            ctypes.POINTER(handle),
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
        self._delete = self._bind(security, "SecKeychainItemDelete", handle)
        self._modify = self._bind(
            security,
            "SecKeychainItemModifyAttributesAndData",
            handle,
            handle,
            length,
            ctypes.c_char_p,
        )
        core = ctypes.CDLL(_CORE_FOUNDATION)
        self._release = core.CFRelease
        self._release.argtypes = [handle]
        self._release.restype = None

    @staticmethod
    def _bind(library, name, *params):
        function = getattr(library, name)
        function.argtypes = params
        function.restype = ctypes.c_int32
        return function

    def _call(self, operation, *args):
        with _INTERACTION_LOCK:
            current = ctypes.c_ubyte()
            if self._get_interactions(ctypes.byref(current)) or self._set_interactions(
                0
            ):
                raise KeychainError(
                    "Fieldwork could not use macOS Keychain without user interaction."
                )
            try:
                return operation(*args)
            finally:
                self._set_interactions(current)

    def _item(self, operation, account, *args):
        return self._call(
            operation,
            self.keychain,
            len(self.service),
            self.service,
            len(account),
            account,
            *args,
        )

    def get(self, account):
        size = ctypes.c_uint32()
        content = ctypes.c_void_p()
        status = self._item(
            self._find,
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
        status = self._item(self._add, account, len(password), password, None)
        if status:
            raise KeychainError(
                f"Fieldwork could not save the workspace key in Keychain ({status})."
            )

    def set(self, account, password):
        item = self._find_item(account)
        if item is None:
            self.add(account, password)
            return
        try:
            status = self._call(self._modify, item, None, len(password), password)
        finally:
            self._release(item)
        if status:
            raise KeychainError(
                f"Fieldwork could not update the Keychain item ({status})."
            )

    def _find_item(self, account):
        item = ctypes.c_void_p()
        status = self._item(self._find, account, None, None, ctypes.byref(item))
        if status == _ITEM_NOT_FOUND:
            return None
        if status:
            raise KeychainError(
                f"Fieldwork could not find the workspace key ({status})."
            )
        return item

    def delete(self, account):
        item = self._find_item(account)
        if item is None:
            return
        try:
            status = self._call(self._delete, item)
        finally:
            self._release(item)
        if status and status != _ITEM_NOT_FOUND:
            raise KeychainError(
                f"Fieldwork could not remove the workspace key ({status})."
            )
