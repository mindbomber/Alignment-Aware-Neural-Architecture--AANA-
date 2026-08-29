"""Small atomic-write helpers for service-generated local artifacts."""

from __future__ import annotations

import os
import pathlib
import secrets
import shutil
import stat
import tempfile
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Iterator


ATOMIC_APPEND_LOCK = threading.Lock()
APPEND_LOCK_TIMEOUT_SECONDS = 10.0
_CONFINED_WRITE_ROOTS: ContextVar[tuple[pathlib.Path, ...]] = ContextVar(
    "aana_confined_write_roots",
    default=(),
)


@dataclass(frozen=True)
class ConfinedFileSnapshot:
    """One handle-derived regular-file snapshot inside an approved root."""

    canonical_path: pathlib.Path
    metadata: os.stat_result
    content: bytes


def _lexical_root(path: pathlib.Path, roots: tuple[pathlib.Path, ...]) -> tuple[pathlib.Path, pathlib.Path]:
    candidate = pathlib.Path(os.path.abspath(path))
    candidate_text = os.path.normcase(str(candidate))
    for raw_root in roots:
        root = raw_root.resolve(strict=True)
        root_text = os.path.normcase(str(root))
        try:
            common = os.path.commonpath([root_text, candidate_text])
        except ValueError:
            continue
        if common == root_text:
            return candidate, root
    raise ValueError("Read target escaped the approved service roots.")


def _read_descriptor(descriptor: int, *, max_bytes: int) -> tuple[os.stat_result, bytes]:
    before = os.fstat(descriptor)
    if not stat.S_ISREG(before.st_mode):
        raise ValueError("Confined reads require a regular file.")
    if before.st_nlink > 1:
        raise ValueError("Confined reads reject files with multiple hard links.")
    if before.st_size > max_bytes:
        raise ValueError("Confined read exceeds the configured byte limit.")
    chunks = []
    remaining = max_bytes + 1
    while remaining > 0:
        chunk = os.read(descriptor, min(1024 * 1024, remaining))
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    content = b"".join(chunks)
    if len(content) > max_bytes:
        raise ValueError("Confined read exceeds the configured byte limit.")
    after = os.fstat(descriptor)
    stable_fields = ("st_dev", "st_ino", "st_mode", "st_size", "st_mtime_ns", "st_nlink")
    if any(getattr(before, field) != getattr(after, field) for field in stable_fields):
        raise ValueError("Confined file changed while it was being read.")
    return after, content


def _snapshot_confined_file_posix(
    candidate: pathlib.Path,
    root: pathlib.Path,
    *,
    max_bytes: int,
) -> ConfinedFileSnapshot:
    relative = candidate.relative_to(root)
    if not relative.parts:
        raise ValueError("Confined reads require a file below the approved root.")
    directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    file_flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptors = [os.open(root, directory_flags)]
    file_descriptor = None
    try:
        for component in relative.parts[:-1]:
            descriptors.append(os.open(component, directory_flags, dir_fd=descriptors[-1]))
        file_descriptor = os.open(relative.parts[-1], file_flags, dir_fd=descriptors[-1])
        metadata, content = _read_descriptor(file_descriptor, max_bytes=max_bytes)
        return ConfinedFileSnapshot(candidate, metadata, content)
    finally:
        if file_descriptor is not None:
            os.close(file_descriptor)
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def _windows_final_path(handle: int) -> pathlib.Path:
    import ctypes
    from ctypes import wintypes

    get_final_path = ctypes.windll.kernel32.GetFinalPathNameByHandleW
    get_final_path.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    get_final_path.restype = wintypes.DWORD
    length = get_final_path(handle, None, 0, 0)
    if not length:
        raise ctypes.WinError(ctypes.get_last_error())
    buffer = ctypes.create_unicode_buffer(length + 1)
    if not get_final_path(handle, buffer, len(buffer), 0):
        raise ctypes.WinError(ctypes.get_last_error())
    value = buffer.value
    if value.startswith("\\\\?\\UNC\\"):
        value = "\\\\" + value[8:]
    elif value.startswith("\\\\?\\"):
        value = value[4:]
    return pathlib.Path(value)


def _snapshot_confined_file_windows(
    candidate: pathlib.Path,
    root: pathlib.Path,
    *,
    max_bytes: int,
) -> ConfinedFileSnapshot:
    import ctypes
    import msvcrt
    from ctypes import wintypes

    create_file = ctypes.windll.kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    close_handle = ctypes.windll.kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL

    generic_read = 0x80000000
    share_read_write_delete = 0x00000001 | 0x00000002 | 0x00000004
    open_existing = 3
    open_reparse_point = 0x00200000
    invalid_handle = wintypes.HANDLE(-1).value
    handle = create_file(
        str(candidate),
        generic_read,
        share_read_write_delete,
        None,
        open_existing,
        open_reparse_point,
        None,
    )
    if handle == invalid_handle:
        raise ctypes.WinError(ctypes.get_last_error())
    descriptor = None
    try:
        final_path = _windows_final_path(handle)
        root_text = os.path.normcase(str(root))
        final_text = os.path.normcase(str(final_path))
        try:
            common = os.path.commonpath([root_text, final_text])
        except ValueError as exc:
            raise ValueError("Read target escaped the approved service roots.") from exc
        if common != root_text:
            raise ValueError("Read target escaped the approved service roots.")
        descriptor = msvcrt.open_osfhandle(int(handle), os.O_RDONLY | getattr(os, "O_BINARY", 0))
        handle = None
        final_info = os.fstat(descriptor)
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        if stat.S_ISLNK(final_info.st_mode) or getattr(final_info, "st_file_attributes", 0) & reparse_flag:
            raise ValueError("Confined reads reject Windows reparse points.")
        metadata, content = _read_descriptor(descriptor, max_bytes=max_bytes)
        return ConfinedFileSnapshot(final_path, metadata, content)
    finally:
        if descriptor is not None:
            os.close(descriptor)
        elif handle is not None:
            close_handle(handle)


def snapshot_confined_file(
    path: str | pathlib.Path,
    *,
    roots: tuple[pathlib.Path, ...],
    max_bytes: int = 64 * 1024 * 1024,
) -> ConfinedFileSnapshot:
    """Read one regular file from the same no-follow handle used for checks."""

    if max_bytes < 1:
        raise ValueError("max_bytes must be positive.")
    candidate, root = _lexical_root(pathlib.Path(path), roots)
    if os.name == "nt":
        return _snapshot_confined_file_windows(candidate, root, max_bytes=max_bytes)
    return _snapshot_confined_file_posix(candidate, root, max_bytes=max_bytes)


def read_confined_bytes(
    path: str | pathlib.Path,
    *,
    roots: tuple[pathlib.Path, ...],
    max_bytes: int = 64 * 1024 * 1024,
) -> bytes:
    return snapshot_confined_file(path, roots=roots, max_bytes=max_bytes).content


@contextmanager
def confined_write_roots(roots: tuple[pathlib.Path, ...]) -> Iterator[None]:
    """Apply service-approved roots to atomic writes in the current request."""

    token = _CONFINED_WRITE_ROOTS.set(tuple(path.resolve(strict=False) for path in roots))
    try:
        yield
    finally:
        _CONFINED_WRITE_ROOTS.reset(token)


def _confined_root_for(path: pathlib.Path) -> pathlib.Path | None:
    roots = _CONFINED_WRITE_ROOTS.get()
    if not roots:
        return None
    resolved = path.resolve(strict=False)
    for root in roots:
        if resolved.is_relative_to(root):
            return root
    raise ValueError("Atomic write target escaped the approved service roots.")


@contextmanager
def _stable_write_parent(target: pathlib.Path) -> Iterator[int | None]:
    """Anchor the target parent during a confined write."""

    root = _confined_root_for(target)
    if root is None:
        yield None
        return

    if os.name != "nt":
        parent = target.parent.resolve(strict=False)
        parent.relative_to(root)
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        directory_fd = os.open(parent, flags)
        try:
            descriptor_path = pathlib.Path(f"/proc/self/fd/{directory_fd}")
            actual_parent = descriptor_path.resolve(strict=True) if descriptor_path.exists() else parent.resolve(strict=True)
            if not actual_parent.is_relative_to(root):
                raise ValueError("Atomic write target escaped the approved service roots.")
            yield directory_fd
        finally:
            os.close(directory_fd)
        return

    import ctypes
    from ctypes import wintypes

    create_file = ctypes.windll.kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    close_handle = ctypes.windll.kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL
    get_attributes = ctypes.windll.kernel32.GetFileAttributesW
    get_attributes.argtypes = [wintypes.LPCWSTR]
    get_attributes.restype = wintypes.DWORD

    file_read_attributes = 0x0080
    share_read_write = 0x00000001 | 0x00000002
    open_existing = 3
    backup_semantics = 0x02000000
    open_reparse_point = 0x00200000
    reparse_attribute = 0x00000400
    invalid_attributes = 0xFFFFFFFF
    invalid_handle = wintypes.HANDLE(-1).value

    parent = target.parent.resolve(strict=False)
    relative = parent.relative_to(root)
    directories = [root]
    current = root
    for part in relative.parts:
        current = current / part
        directories.append(current)

    handles = []
    try:
        for directory in directories:
            handle = create_file(
                str(directory),
                file_read_attributes,
                share_read_write,
                None,
                open_existing,
                backup_semantics | open_reparse_point,
                None,
            )
            if handle == invalid_handle:
                raise ctypes.WinError(ctypes.get_last_error())
            handles.append(handle)
            attributes = get_attributes(str(directory))
            if attributes == invalid_attributes:
                raise ctypes.WinError(ctypes.get_last_error())
            if attributes & reparse_attribute:
                raise ValueError("Atomic write path cannot contain a Windows reparse point.")
        yield None
    finally:
        for handle in reversed(handles):
            close_handle(handle)


def _open_temporary(target: pathlib.Path, directory_fd: int | None) -> tuple[int, pathlib.Path | str]:
    if directory_fd is None:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{target.name}.",
            suffix=".tmp",
            dir=target.parent,
        )
        return descriptor, pathlib.Path(temporary_name)
    while True:
        temporary_name = f".{target.name}.{secrets.token_hex(12)}.tmp"
        try:
            descriptor = os.open(
                temporary_name,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                0o600,
                dir_fd=directory_fd,
            )
            return descriptor, temporary_name
        except FileExistsError:
            continue


def _remove_temporary(temporary: pathlib.Path | str, directory_fd: int | None) -> None:
    try:
        if directory_fd is None:
            pathlib.Path(temporary).unlink()
        else:
            os.unlink(str(temporary), dir_fd=directory_fd)
    except FileNotFoundError:
        pass


def atomic_write_bytes(path: str | pathlib.Path, content: bytes) -> pathlib.Path:
    """Write through a private sibling and atomically replace the target entry."""

    target = pathlib.Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with _stable_write_parent(target) as directory_fd:
        descriptor, temporary = _open_temporary(target, directory_fd)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            if directory_fd is None:
                os.replace(temporary, target)
            else:
                os.replace(str(temporary), target.name, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
        finally:
            _remove_temporary(temporary, directory_fd)
    return target


def atomic_write_text(
    path: str | pathlib.Path,
    content: str,
    *,
    encoding: str = "utf-8",
) -> pathlib.Path:
    return atomic_write_bytes(path, content.encode(encoding))


def atomic_append_text(
    path: str | pathlib.Path,
    content: str,
    *,
    encoding: str = "utf-8",
) -> pathlib.Path:
    """Append with bounded memory, cross-process serialization, and atomic replace."""

    target = pathlib.Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with ATOMIC_APPEND_LOCK:
        with _stable_write_parent(target) as directory_fd:
            lock_name = f".{target.name}.append.lock"
            lock_path = target.with_name(lock_name)
            deadline = time.monotonic() + APPEND_LOCK_TIMEOUT_SECONDS
            lock_descriptor = None
            while lock_descriptor is None:
                try:
                    if directory_fd is None:
                        lock_descriptor = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                    else:
                        lock_descriptor = os.open(
                            lock_name,
                            os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                            0o600,
                            dir_fd=directory_fd,
                        )
                except FileExistsError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for append lock: {lock_path.name}")
                    time.sleep(0.01)

            temporary = None
            try:
                os.write(lock_descriptor, f"{os.getpid()}\n".encode("ascii"))
                descriptor, temporary = _open_temporary(target, directory_fd)
                with os.fdopen(descriptor, "wb") as destination:
                    try:
                        link_info = (
                            target.lstat()
                            if directory_fd is None
                            else os.stat(target.name, dir_fd=directory_fd, follow_symlinks=False)
                        )
                    except FileNotFoundError:
                        link_info = None
                    if link_info is not None:
                        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
                        file_attributes = getattr(link_info, "st_file_attributes", 0)
                        if stat.S_ISLNK(link_info.st_mode) or (reparse_flag and file_attributes & reparse_flag):
                            raise ValueError("Atomic append target cannot be a symbolic link or reparse point.")
                        open_flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
                        source_descriptor = (
                            os.open(target, open_flags)
                            if directory_fd is None
                            else os.open(target.name, open_flags, dir_fd=directory_fd)
                        )
                        with os.fdopen(source_descriptor, "rb") as source:
                            source_info = os.fstat(source.fileno())
                            if stat.S_ISREG(source_info.st_mode) and source_info.st_nlink > 1:
                                raise ValueError("Atomic append target cannot have multiple hard links.")
                            shutil.copyfileobj(source, destination, length=1024 * 1024)
                    destination.write(content.encode(encoding))
                    destination.flush()
                    os.fsync(destination.fileno())
                if directory_fd is None:
                    os.replace(temporary, target)
                else:
                    os.replace(str(temporary), target.name, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
            finally:
                if temporary is not None:
                    _remove_temporary(temporary, directory_fd)
                os.close(lock_descriptor)
                try:
                    if directory_fd is None:
                        lock_path.unlink()
                    else:
                        os.unlink(lock_name, dir_fd=directory_fd)
                except FileNotFoundError:
                    pass
    return target
