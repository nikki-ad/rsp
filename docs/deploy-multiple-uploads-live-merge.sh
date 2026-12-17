#!/usr/bin/env bash
# Run as root with BASE_SOURCE NEW_SOURCE NEW_SHA
set -Eeuo pipefail
umask 077
app=/srv/rsp
base=33fcb453da964b15d5edc89d88eb293d6765a148
old_src=$(realpath "${1:?base source required}")
src=$(realpath "${2:?new source required}")
new=${3:?revision required}
py=$app/venv/bin/python
host=rsp.roshangaran-elementary.com
[[ $EUID -eq 0 && $new =~ ^[0-9a-f]{40}$ ]]
revision=$(cat "$app/.deployment-revision")
[[ $revision == "$base" || $revision == 21b822ee281cc1e85881774b8385d58309ff679d ]]
test -x "$py"
systemctl is-active --quiet rsp nginx postgresql
stage=$(mktemp -d /tmp/rsp-multi-check-XXXXXXXX)
backup=$(mktemp -d /srv/rsp-backups/multiple-uploads-XXXXXXXX)
chmod 700 "$backup"
export old_src src app backup
# Preserve the live variants of these three files; modify staging only.
"$py" - <<'PY'
import os
from pathlib import Path
old, new, live = (Path(os.environ[k]) for k in ("old_src", "src", "app"))
def transform(path, data):
    if path == "dashboard/forms.py":
        changes = [
            (b"class AnnouncementForm(forms.ModelForm):", b"class AnnouncementForm(MultipleUploadsMixin, forms.ModelForm):"),
            (b"class ReportCardForm(forms.ModelForm):", b"class ReportCardForm(MultipleUploadsMixin, forms.ModelForm):"),
        ]
        for a,b in changes:
            if data.count(a) != 1: raise SystemExit("Unexpected form structure: " + path)
            data = data.replace(a,b,1)
        return b"from core.attachments import MultipleUploadsMixin\n" + data
    names = ("announcement", "report_card") if path == "dashboard/crud.py" else ("message",)
    for name in names:
        a = ("            " + name + ".save()\n").encode()
        b = a + ("            form.save_attachments(" + name + ")\n").encode()
        if data.count(a) != 1: raise SystemExit("Unexpected save structure: " + path)
        data = data.replace(a,b,1)
    return data
pending = []
for path in ("dashboard/forms.py", "dashboard/crud.py", "messaging/views.py"):
    original = (old/path).read_bytes()
    target = (new/path).read_bytes()
    if transform(path, original) != target:
        raise SystemExit("Unexpected feature changes: " + path)
    current = (live/path).read_bytes()
    merged = transform(path, current)
    compile(merged, path, "exec")
    pending.append((path,current,merged))
for path,current,merged in pending:
    (old/path).write_bytes(current)
    (new/path).write_bytes(merged)
    print("Preserved live changes:", path, flush=True)
PY
# Compare every changed repository file to the running installation.
"$py" - <<'PY'
import os, hashlib
from pathlib import Path
old, new, app, backup = map(lambda k: Path(os.environ[k]), ("old_src","src","app","backup"))
def digest(p):
    return hashlib.sha256(p.read_bytes()).digest() if p.is_file() else None
a = {p.relative_to(old) for p in old.rglob("*") if p.is_file()}
b = {p.relative_to(new) for p in new.rglob("*") if p.is_file()}
changed = sorted(p for p in a | b if digest(old/p) != digest(new/p))
if not changed:
    raise SystemExit("No changes found")
existing, added = [], []
for p in changed:
    if p.parts[0] == "docs":
        continue
    if p not in b:
        raise SystemExit(f"Deletion requires manual review: {p}")
    if p in a:
        if digest(app/p) != digest(old/p):
            raise SystemExit(f"Live file differs from base: {p}")
        dest = backup/"files"/p
        dest.parent.mkdir(parents=True, exist_ok=True)
        import shutil
        shutil.copy2(app/p, dest)
        existing.append(p.as_posix())
    else:
        if (app/p).exists():
            raise SystemExit(f"New file already exists: {p}")
        added.append(p.as_posix())
    compile((new/p).read_bytes(), str(p), "exec") if p.suffix == ".py" else None
(backup/"existing.txt").write_text("\n".join(existing)+"\n")
(backup/"added.txt").write_text("\n".join(added)+"\n")
print("Preflight files:", len(existing), "updated,", len(added), "new")
PY
cp -a "$app/.deployment-revision" "$backup/revision"
# Run the new tests against an isolated SQLite database and temporary media.
cat > "$stage/rsp_upload_test_settings.py" <<'PY'
from rsp.settings import *
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
MEDIA_ROOT = __import__("os").environ["RSP_TEST_MEDIA"]
PY
mkdir "$stage/media"
(
 cd "$src"
 export PYTHONPATH="$stage:$src" DJANGO_SETTINGS_MODULE=rsp_upload_test_settings RSP_TEST_MEDIA="$stage/media"
 "$py" manage.py test core.test_multiple_uploads --noinput
)
django() (
 set -a
 source /etc/rsp/rsp.env
 set +a
 cd "$app"
 "$py" manage.py "$@"
)
# Manual database backup, using the configured Django connection.
export RSP_DUMP="$backup/database.dump"
django shell -c 'import os, subprocess; from django.db import connection; d=connection.settings_dict; assert "postgresql" in d["ENGINE"]; env=os.environ.copy(); env.update({k:str(v) for k,v in {"PGDATABASE":d["NAME"],"PGUSER":d["USER"],"PGPASSWORD":d["PASSWORD"],"PGHOST":d["HOST"],"PGPORT":d["PORT"]}.items() if v}); subprocess.run(["pg_dump","-Fc","-f",os.environ["RSP_DUMP"]],env=env,check=True)' 
(cd "$backup" && sha256sum database.dump > database.sha256 && sha256sum -c database.sha256)
rollback() {
 rc=$?
 trap - ERR
 set +e
 echo "Deployment failed; restoring files from $backup" >&2
 systemctl stop rsp
 while IFS= read -r f; do
   [[ -n $f ]] && cp -a "$backup/files/$f" "$app/$f"
 done < "$backup/existing.txt"
 while IFS= read -r f; do
   [[ -n $f ]] && rm -f -- "$app/$f"
 done < "$backup/added.txt"
 cp -a "$backup/revision" "$app/.deployment-revision"
 systemctl start rsp
 echo "Database backup retained. Additive migration may remain applied." >&2
 exit "$rc"
}
trap rollback ERR
systemctl stop rsp
for list in existing added; do
 while IFS= read -r f; do
   [[ -z $f ]] && continue
   mkdir -p "$app/$(dirname "$f")"
   if [[ $list == existing ]]; then
     cat "$src/$f" > "$app/$f"
   else
     install -m 644 "$src/$f" "$app/$f"
   fi
 done < "$backup/$list.txt"
done
django check
django migrate core 0001_extra_attachment --noinput
systemctl start rsp
systemctl is-active --quiet rsp
curl -fsS --retry 5 --retry-delay 2 --resolve "$host:443:127.0.0.1" "https://$host/accounts/login/" -o /dev/null
printf '%s\n' "$new" > "$app/.deployment-revision"
trap - ERR
echo "Deployment complete. Backup: $backup"
