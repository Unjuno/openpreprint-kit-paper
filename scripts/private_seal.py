#!/usr/bin/env python3
"""Create/verify local HMAC commitments for confidential records.

NEVER place originals or secret keys inside a public GitHub repository.
The receipt alone is only a commitment; it is NOT a timestamp, clinical validation,
consent proof, identity proof, or protection from deletion. A verifier who receives
an original and its per-record secret can establish a match to an anchored receipt.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sys

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = b'OpenPreprint-Kit private record commitment v1\x00'
MAX_BYTES = 100 * 1024 * 1024
ID_RE = re.compile(r'[0-9a-f]{32}\Z', re.ASCII)
HEX_RE = re.compile(r'[0-9a-f]{64}\Z', re.ASCII)


def _windows_current_user_sid() -> str:
    """Return the process token SID without relying on localized account names."""
    if os.name != 'nt':
        raise OSError('Windows SID lookup is only available on Windows')
    from ctypes import wintypes

    advapi = ctypes.WinDLL('Advapi32', use_last_error=True)
    kernel = ctypes.WinDLL('Kernel32', use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi.OpenProcessToken.restype = wintypes.BOOL
    advapi.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                           wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    advapi.GetTokenInformation.restype = wintypes.BOOL
    advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    advapi.ConvertSidToStringSidW.restype = wintypes.BOOL
    token = wintypes.HANDLE()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    sid_text = wintypes.LPWSTR()
    try:
        needed = wintypes.DWORD()
        advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(needed))
        if not needed.value:
            raise ctypes.WinError(ctypes.get_last_error())
        buffer = ctypes.create_string_buffer(needed.value)

        class SID_AND_ATTRIBUTES(ctypes.Structure):
            _fields_ = [('Sid', ctypes.c_void_p), ('Attributes', wintypes.DWORD)]

        class TOKEN_USER(ctypes.Structure):
            _fields_ = [('User', SID_AND_ATTRIBUTES)]

        if not advapi.GetTokenInformation(token, 1, buffer, needed, ctypes.byref(needed)):
            raise ctypes.WinError(ctypes.get_last_error())
        user = ctypes.cast(buffer, ctypes.POINTER(TOKEN_USER)).contents
        if not advapi.ConvertSidToStringSidW(user.User.Sid, ctypes.byref(sid_text)):
            raise ctypes.WinError(ctypes.get_last_error())
        return sid_text.value
    finally:
        if sid_text:
            kernel.LocalFree(sid_text)
        kernel.CloseHandle(token)


def _windows_key_acl_is_safe(path: Path) -> bool:
    """Require a protected DACL with only the current user's full-control ACE."""
    if os.name != 'nt':
        return True
    from ctypes import wintypes

    advapi = ctypes.WinDLL('Advapi32', use_last_error=True)
    kernel = ctypes.WinDLL('Kernel32', use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    advapi.GetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p)]
    advapi.GetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi.GetSecurityDescriptorControl.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.WORD),
                                                    ctypes.POINTER(wintypes.DWORD)]
    advapi.GetSecurityDescriptorControl.restype = wintypes.BOOL
    advapi.GetAclInformation.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_int]
    advapi.GetAclInformation.restype = wintypes.BOOL
    advapi.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    advapi.GetAce.restype = wintypes.BOOL
    advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    advapi.ConvertSidToStringSidW.restype = wintypes.BOOL
    owner = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    descriptor = ctypes.c_void_p()
    result = advapi.GetNamedSecurityInfoW(
        str(path), 1, 0x00000001 | 0x00000004,
        ctypes.byref(owner), None, ctypes.byref(dacl), None, ctypes.byref(descriptor))
    if result != 0:
        return False
    try:
        revision = wintypes.DWORD()
        control = wintypes.WORD()
        if not advapi.GetSecurityDescriptorControl(descriptor, ctypes.byref(control), ctypes.byref(revision)):
            return False
        if not (control.value & 0x1000) or not dacl.value:  # SE_DACL_PROTECTED
            return False

        class ACL_SIZE_INFORMATION(ctypes.Structure):
            _fields_ = [('AceCount', wintypes.DWORD), ('AclBytesInUse', wintypes.DWORD),
                        ('AclBytesFree', wintypes.DWORD)]

        info = ACL_SIZE_INFORMATION()
        if not advapi.GetAclInformation(dacl, ctypes.byref(info), ctypes.sizeof(info), 2):
            return False
        if info.AceCount != 1:
            return False
        ace = ctypes.c_void_p()
        if not advapi.GetAce(dacl, 0, ctypes.byref(ace)):
            return False

        class ACE_HEADER(ctypes.Structure):
            _fields_ = [('AceType', ctypes.c_ubyte), ('AceFlags', ctypes.c_ubyte), ('AceSize', wintypes.WORD)]

        class ACCESS_ALLOWED_ACE(ctypes.Structure):
            _fields_ = [('Header', ACE_HEADER), ('Mask', wintypes.DWORD), ('SidStart', wintypes.DWORD)]

        allow = ctypes.cast(ace, ctypes.POINTER(ACCESS_ALLOWED_ACE)).contents
        if allow.Header.AceType != 0 or allow.Header.AceFlags != 0:  # ACCESS_ALLOWED, no inheritance or propagation flags
            return False
        if allow.Mask != 0x001F01FF:  # FILE_ALL_ACCESS
            return False
        ace_sid = ctypes.c_void_p(ace.value + ACCESS_ALLOWED_ACE.SidStart.offset)
        ace_sid_text = wintypes.LPWSTR()
        if not advapi.ConvertSidToStringSidW(ace_sid, ctypes.byref(ace_sid_text)):
            return False
        try:
            return (ace_sid_text.value == _windows_current_user_sid()
                    and _sid_string(owner) == ace_sid_text.value)
        finally:
            kernel.LocalFree(ace_sid_text)
    finally:
        if descriptor:
            kernel.LocalFree(descriptor)


def _sid_string(sid: ctypes.c_void_p) -> str:
    from ctypes import wintypes
    advapi = ctypes.WinDLL('Advapi32', use_last_error=True)
    kernel = ctypes.WinDLL('Kernel32', use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    advapi.ConvertSidToStringSidW.restype = wintypes.BOOL
    value = wintypes.LPWSTR()
    if not advapi.ConvertSidToStringSidW(sid, ctypes.byref(value)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return value.value
    finally:
        kernel.LocalFree(value)


def _write_private_key(path: Path, key: bytes) -> None:
    """Create the key exclusively with a restrictive Windows DACL or POSIX mode."""
    if os.name != 'nt':
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        try:
            with os.fdopen(fd, 'wb') as handle:
                fd = -1
                handle.write(key)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        finally:
            if fd >= 0:
                os.close(fd)
        return

    from ctypes import wintypes
    advapi = ctypes.WinDLL('Advapi32', use_last_error=True)
    kernel = ctypes.WinDLL('Kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    kernel.WriteFile.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [wintypes.LPCWSTR,
        wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD)]
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    sid = _windows_current_user_sid()
    descriptor = ctypes.c_void_p()
    if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            f'D:P(A;;FA;;;{sid})', 1, ctypes.byref(descriptor), None):
        raise ctypes.WinError(ctypes.get_last_error())

    class SECURITY_ATTRIBUTES(ctypes.Structure):
        _fields_ = [('nLength', wintypes.DWORD), ('lpSecurityDescriptor', ctypes.c_void_p),
                    ('bInheritHandle', wintypes.BOOL)]

    attributes = SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), descriptor, False)
    handle = kernel.CreateFileW(str(path), 0x40000000, 0, ctypes.byref(attributes), 1,
                                0x00000080 | 0x00200000, None)  # CREATE_NEW, OPEN_REPARSE_POINT
    invalid = ctypes.c_void_p(-1).value
    if handle == invalid:
        kernel.LocalFree(descriptor)
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        written = wintypes.DWORD()
        data = ctypes.create_string_buffer(key)
        if not kernel.WriteFile(handle, data, len(key), ctypes.byref(written), None) or written.value != len(key):
            raise ctypes.WinError(ctypes.get_last_error())
    except BaseException:
        kernel.CloseHandle(handle)
        handle = None
        path.unlink(missing_ok=True)
        raise
    finally:
        if handle is not None:
            kernel.CloseHandle(handle)
        kernel.LocalFree(descriptor)


def commit_file(path: Path, key: bytes) -> str:
    if len(key) != 32 or path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError('invalid private source/key or record size exceeded')
    digester = hmac.new(key, DOMAIN, hashlib.sha256)
    total = 0
    with path.open('rb') as stream:
        while block := stream.read(1024 * 1024):
            total += len(block)
            if total > MAX_BYTES:
                raise ValueError('private record exceeded 100 MiB')
            digester.update(block)
    return digester.hexdigest()


def ensure_outside_root(path: Path) -> None:
    if path.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError('confidential original and secret key MUST remain outside the public repository')


def receipt_data(receipt: Path) -> dict:
    from json import loads
    def no_duplicates(items):
        obj = {}
        for k, v in items:
            if k in obj:
                raise ValueError('duplicate JSON keys in private receipt')
            obj[k] = v
        return obj
    if receipt.is_symlink() or not receipt.is_file() or receipt.stat().st_size > 4096:
        raise ValueError('invalid receipt')
    data = loads(receipt.read_text('utf-8'), object_pairs_hook=no_duplicates)
    if (not isinstance(data, dict) or set(data) != {'schema_version', 'record_id', 'algorithm', 'commitment'}
            or type(data['schema_version']) is not int or data['schema_version'] != 1
            or data['algorithm'] != 'HMAC-SHA256'
            or not isinstance(data['record_id'], str) or not ID_RE.fullmatch(data['record_id'])
            or not isinstance(data['commitment'], str) or not HEX_RE.fullmatch(data['commitment'])
            or receipt.name != data['record_id'] + '.json'):
        raise ValueError('malformed or misnamed receipt')
    return data


def seal(source: Path, key_path: Path) -> Path:
    ensure_outside_root(source)
    ensure_outside_root(key_path)
    if key_path.parent.is_symlink() or not key_path.parent.is_dir():
        raise ValueError('secret directory must already exist and must not be a symlink')
    key = secrets.token_bytes(32)
    commitment = commit_file(source, key)
    rid = secrets.token_hex(16)
    receipt_dir = ROOT / 'evidence' / 'commitments'
    receipt_dir.mkdir(parents=True, exist_ok=True)
    receipt_path = receipt_dir / (rid + '.json')
    if receipt_path.exists() or key_path.exists() or key_path.is_symlink():
        raise ValueError('receipt or private key already exists; refuse overwrite')
    receipt = {'schema_version': 1, 'record_id': rid,
               'algorithm': 'HMAC-SHA256', 'commitment': commitment}
    key_created = False
    receipt_created = False
    try:
        _write_private_key(key_path, key)
        key_created = True
        if os.name == 'nt' and not _windows_key_acl_is_safe(key_path):
            raise OSError('private key ACL is unsafe or unverifiable')
        with receipt_path.open('x', encoding='utf-8') as handle:
            receipt_created = True
            json.dump(receipt, handle, sort_keys=True, separators=(',', ':'))
            handle.write('\n')
    except BaseException:
        # CREATE_NEW/O_EXCL may lose a concurrent race. Never remove a file
        # that this invocation did not create.
        if key_created:
            key_path.unlink(missing_ok=True)
        if receipt_created:
            receipt_path.unlink(missing_ok=True)
        raise
    return receipt_path


def verify(source: Path, key_path: Path, receipt_path: Path) -> bool:
    ensure_outside_root(source)
    ensure_outside_root(key_path)
    data = receipt_data(receipt_path)
    if key_path.is_symlink() or not key_path.is_file():
        raise ValueError('private key missing or unsafe')
    if os.name == 'nt' and not _windows_key_acl_is_safe(key_path):
        raise ValueError('private key ACL is unsafe or unverifiable')
    key = key_path.read_bytes()
    return hmac.compare_digest(commit_file(source, key), data['commitment'])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('seal')
    p.add_argument('original', type=Path)
    p.add_argument('--key-output', type=Path, required=True)
    p = sub.add_parser('verify')
    p.add_argument('original', type=Path)
    p.add_argument('--key', type=Path, required=True)
    p.add_argument('--receipt', type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.cmd == 'seal':
            receipt = seal(args.original, args.key_output)
            print('PASS: created public, non-identifying commitment receipt ' + receipt.relative_to(ROOT).as_posix())
            print('Keep the 256-bit per-record key outside GitHub; never upload your confidential original.')
        else:
            if not verify(args.original, args.key, args.receipt):
                print('FAIL: original record does not match sealed commitment', file=sys.stderr)
                return 1
            print('PASS: confidential record matches independently provided key and public receipt')
            print('NOTE: no timestamp was checked; verify the release manifest and RFC 3161 evidence separately.')
        return 0
    except (ValueError, OSError, UnicodeError, TypeError) as exc:
        print('FAIL: confidential record seal/verification rejected: ' + type(exc).__name__, file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
