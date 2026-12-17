#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
app=/srv/rsp
base=525c1c659e9717d41deb886e0d923ae995ec439d
old_src=$(realpath "${1:?base directory required}")
src=$(realpath "${2:?source directory required}")
new=${3:?revision required}
py=$app/venv/bin/python
host=rsp.roshangaran-elementary.com
[[ $EUID -eq 0 && $new =~ ^[0-9a-f]{40}$ ]]
test "$(cat "$app/.deployment-revision")" = "$base"
test -x "$py"
systemctl is-active --quiet rsp nginx postgresql
stage=$(mktemp -d /tmp/rsp-bundle-check-XXXXXXXX)
backup=$(mktemp -d /srv/rsp-backups/individual-downloads-XXXXXXXX)
export old_src src app backup
"$py" - <<'PY'
import os, shutil
from pathlib import Path
old, new, live, backup = (Path(os.environ[k]) for k in ("old_src","src","app","backup"))
def content(p):
    return p.read_bytes() if p.is_file() else None
a = {p.relative_to(old) for p in old.rglob("*") if p.is_file()}
b = {p.relative_to(new) for p in new.rglob("*") if p.is_file()}
existing, added = [], []
for p in sorted(a | b):
    if p.parts[0] == "docs" or content(old/p) == content(new/p):
        continue
    if p not in b:
        raise SystemExit(f"Deletion not supported: {p}")
    if content(live/p) != content(old/p):
        raise SystemExit(f"Live file differs from base: {p}")
    if p.suffix == ".py":
        compile(content(new/p), str(p), "exec")
    if p in a:
        dest = backup/"files"/p
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(live/p, dest)
        existing.append(p.as_posix())
    else:
        added.append(p.as_posix())
if not existing:
    raise SystemExit("No changes found")
(backup/"existing.txt").write_text("\n".join(existing)+"\n")
(backup/"added.txt").write_text("\n".join(added)+"\n")
print("Preflight:", len(existing), "updated,", len(added), "new", flush=True)
PY
cp -a "$app/.deployment-revision" "$backup/revision"
cat > "$stage/rsp_bundle_test_settings.py" <<'PY'
from rsp.settings import *
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
MEDIA_ROOT = __import__("os").environ["RSP_TEST_MEDIA"]
PY
mkdir "$stage/media"
(
 cd "$src"
 export PYTHONPATH="$stage:$src" DJANGO_SETTINGS_MODULE=rsp_bundle_test_settings RSP_TEST_MEDIA="$stage/media"
 "$py" manage.py test core.test_attachment_bundles --noinput
)
django() (
 set -a
 source /etc/rsp/rsp.env
 set +a
 cd "$app"
 "$py" manage.py "$@"
)
rollback() {
 rc=$?
 trap - ERR
 set +e
 echo "Restoring files from $backup" >&2
 systemctl stop rsp
 while IFS= read -r f; do
   [[ -n $f ]] && cp -a "$backup/files/$f" "$app/$f"
 done < "$backup/existing.txt"
 while IFS= read -r f; do
   [[ -n $f ]] && rm -f -- "$app/$f"
 done < "$backup/added.txt"
 cp -a "$backup/revision" "$app/.deployment-revision"
 systemctl start rsp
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
systemctl start rsp
systemctl is-active --quiet rsp
curl -fsS --retry 5 --retry-delay 2 --resolve "$host:443:127.0.0.1" "https://$host/accounts/login/" -o /dev/null
printf '%s\n' "$new" > "$app/.deployment-revision"
trap - ERR
echo "Deployment complete. Backup: $backup"
