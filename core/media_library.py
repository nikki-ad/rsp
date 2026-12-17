"""Filesystem inventory for the staff media manager."""
import os
import stat
from datetime import datetime, timezone
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from django.apps import apps
from django.conf import settings
from django.core import signing
from django.core.exceptions import SuspiciousFileOperation
from django.db.models import FileField

from .attachments import ExtraAttachment

SALT = "rsp.media-library.v1"


def roots():
    if not settings.MEDIA_ROOT:
        raise SuspiciousFileOperation("MEDIA_ROOT is not configured")
    result = {
        "media": Path(settings.MEDIA_ROOT).resolve(),
        "exam": Path(getattr(settings, "EXAM_PRIVATE_ROOT", Path(settings.BASE_DIR) / "private_exam_files")).resolve(),
    }
    if any(p == p.parent or p == Path(settings.BASE_DIR).resolve() for p in result.values()):
        raise SuspiciousFileOperation("Unsafe media root")
    if result["media"] == result["exam"] or result["media"] in result["exam"].parents or result["exam"] in result["media"].parents:
        raise SuspiciousFileOperation("Media roots must be separate")
    return result


def storage_path(storage, name):
    return Path(storage.path(name)).resolve()


def references():
    """Fail closed if any file reference cannot be inspected."""
    found = {}
    def add(storage, name, label, pk):
        if not name:
            return
        path = storage_path(storage, str(name))
        found.setdefault(path, []).append(f"{label} · {pk}")
    for model in apps.get_models():
        if model._meta.proxy or model._meta.swapped:
            continue
        for field in model._meta.concrete_fields:
            if isinstance(field, FileField):
                for pk, name in model._base_manager.exclude(**{field.name: ""}).values_list("pk", field.name).iterator():
                    add(field.storage, name, str(model._meta.verbose_name), pk)
    for extra in ExtraAttachment.objects.select_related("content_type").iterator():
        add(extra.storage(), extra.stored_name, "پیوست", extra.object_id)
    return found


def token_for(root, relative, info):
    return signing.dumps([root, relative, info.st_size, info.st_mtime_ns], salt=SALT)


def unpack(token):
    root, relative, size, modified = signing.loads(token, salt=SALT)
    parts = PurePosixPath(relative).parts
    if root not in roots() or not parts or PurePosixPath(relative).is_absolute() or any(
        p in {".", ".."} or "\\" in p for p in parts
    ):
        raise SuspiciousFileOperation("Invalid media path")
    return root, parts, size, modified


@contextmanager
def open_parent(token):
    root, parts, size, modified = unpack(token)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(roots()[root], flags)
    try:
        for part in parts[:-1]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or (info.st_size, info.st_mtime_ns) != (size, modified):
            raise SuspiciousFileOperation("File changed; refresh the inventory")
        yield fd, parts[-1], roots()[root].joinpath(*parts)
    finally:
        os.close(fd)


def inventory(refs):
    seen = set()
    def fail(error):
        raise error
    for root, directory in roots().items():
        if not directory.exists():
            continue
        for current, dirs, names in os.walk(directory, followlinks=False, onerror=fail):
            dirs[:] = [d for d in dirs if not (Path(current) / d).is_symlink()]
            for name in names:
                path = Path(current) / name
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode) or path in seen:
                    continue
                seen.add(path)
                relative = path.relative_to(directory).as_posix()
                yield {
                    "name": relative, "root": root, "size": info.st_size,
                    "modified": datetime.fromtimestamp(info.st_mtime, timezone.utc), "references": refs.get(path, []),
                    "token": token_for(root, relative, info),
                }

def detach_references(full):
    """Clear file fields and remove extra attachment links without deleting parent records."""
    changed = 0
    for model in apps.get_models():
        if model._meta.proxy or model._meta.swapped:
            continue
        for field in model._meta.concrete_fields:
            if not isinstance(field, FileField):
                continue
            if not hasattr(field.storage, "path"):
                raise SuspiciousFileOperation("Cannot inspect storage")
            qs = model._base_manager.exclude(**{field.name: ""}).exclude(**{field.name + "__isnull": True})
            for pk, name in qs.select_for_update().values_list("pk", field.name).iterator():
                if storage_path(field.storage, name) == full:
                    changed += model._base_manager.filter(pk=pk, **{field.name: name}).update(
                        **{field.name: None if field.null else ""})
    for extra in ExtraAttachment.objects.select_for_update().select_related("content_type").iterator():
        if storage_path(extra.storage(), extra.stored_name) == full:
            # The normal delete signal also deletes the physical file. Unlink it once,
            # after commit and after checking remaining references.
            ExtraAttachment.objects.filter(pk=extra.pk)._raw_delete(ExtraAttachment.objects.db)
            changed += 1
    return changed
