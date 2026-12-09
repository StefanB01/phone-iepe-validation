"""Kinova login kept in the Windows Credential Manager (protected by Windows for this user account).

  credentiale.py salveaza   asks the user name and the password once and stores them
  credentiale.py sterge     removes them

The scripts read them from there, so an unattended series needs no typing. Nothing is
written to a file in this folder. Target name in the Credential Manager: catmaneasy-kinova.
"""
from __future__ import annotations

import ctypes
import getpass
import sys

TARGET = "catmaneasy-kinova"
CRED_TYPE_GENERIC, CRED_PERSIST_LOCAL_MACHINE = 1, 2


def _api():
    from ctypes import wintypes as W

    class FILETIME(ctypes.Structure):
        _fields_ = [("lo", W.DWORD), ("hi", W.DWORD)]

    class CREDENTIAL(ctypes.Structure):
        _fields_ = [("Flags", W.DWORD), ("Type", W.DWORD), ("TargetName", W.LPWSTR), ("Comment", W.LPWSTR),
                    ("LastWritten", FILETIME), ("CredentialBlobSize", W.DWORD),
                    ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", W.DWORD),
                    ("AttributeCount", W.DWORD), ("Attributes", ctypes.c_void_p), ("TargetAlias", W.LPWSTR),
                    ("UserName", W.LPWSTR)]
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    adv.CredReadW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, ctypes.POINTER(ctypes.POINTER(CREDENTIAL))]
    adv.CredWriteW.argtypes = [ctypes.POINTER(CREDENTIAL), W.DWORD]
    adv.CredDeleteW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD]
    adv.CredFree.argtypes = [ctypes.c_void_p]
    return adv, CREDENTIAL


def read():
    """(user, password) or None."""
    try:
        adv, CREDENTIAL = _api()
    except (OSError, AttributeError):
        return None
    p = ctypes.POINTER(CREDENTIAL)()
    if not adv.CredReadW(TARGET, CRED_TYPE_GENERIC, 0, ctypes.byref(p)):
        return None
    try:
        c = p.contents
        blob = bytes(c.CredentialBlob[i] for i in range(c.CredentialBlobSize))
        return c.UserName, blob.decode("utf-16-le")
    finally:
        adv.CredFree(p)


def save(user, password):
    adv, CREDENTIAL = _api()
    data = password.encode("utf-16-le")
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    c = CREDENTIAL()
    c.Type, c.TargetName, c.UserName = CRED_TYPE_GENERIC, TARGET, user
    c.CredentialBlobSize, c.CredentialBlob = len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
    c.Persist, c.Comment = CRED_PERSIST_LOCAL_MACHINE, "Kinova Gen3, scripturile din catmaneasy\\buletin_testare"
    if not adv.CredWriteW(ctypes.byref(c), 0):
        raise OSError(ctypes.get_last_error(), "CredWriteW a esuat")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["salveaza"]:
        user = input("Utilizator Kinova: ").strip()
        password = getpass.getpass("Parola Kinova (nu se afiseaza): ")
        save(user, password)
        print(f"Salvat in Windows Credential Manager ({TARGET}). Seria autonoma nu mai cere nimic.")
        return 0
    if argv[:1] == ["sterge"]:
        adv, _ = _api()
        ok = adv.CredDeleteW(TARGET, CRED_TYPE_GENERIC, 0)
        print("Sters." if ok else "Nu exista.")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
