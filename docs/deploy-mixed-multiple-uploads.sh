#!/usr/bin/env bash
# Deploy only from the verified production media-library revision.
# Usage: sudo bash this-script BASE_SOURCE NEW_SOURCE NEW_SHA
set -Eeuo pipefail
umask 077
app=/srv/rsp
base=d86dd9acfaf37d29313ef0740775122e5a3aa4c4
old_src=$(realpath "${1:?base directory required}")
src=$(realpath "${2:?source directory required}")
new=${3:?revision required}
py=$app/venv/bin/python
host=rsp.roshangaran-elementary.com
[[ $EUID -eq 0 && $new =~ ^[0-9a-f]{40}$ && $new != "$base" ]]
test "$(cat "$app/.deployment-revision")" = "$base"
test -x "$py"
for service in rsp nginx postgresql; do systemctl is-active --quiet "$service"; done
nginx -t
echo '===== CHECKING LIVE FILES ====='
stage=$(mktemp -d /tmp/rsp-mixed-upload-test-XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
backup=$(mktemp -d /srv/rsp-backups/mixed-uploads-XXXXXXXX)
export old_src src app backup
"$py" - <<'PY'
import os, shutil, hashlib
from pathlib import Path
old, new, live, backup = (Path(os.environ[k]) for k in ("old_src", "src", "app", "backup"))
def content(path):
    return path.read_bytes() if path.is_file() else None
a = {p.relative_to(old) for p in old.rglob("*") if p.is_file()}
b = {p.relative_to(new) for p in new.rglob("*") if p.is_file()}
existing, added, errors = [], [], []
for p in sorted(a | b):
    if p.parts[0] == "docs" or content(old/p) == content(new/p):
        continue
    if p not in b:
        errors.append(f"Deletion not supported: {p}")
        continue
    live_bytes = content(live/p)
    if p.as_posix() == "dashboard/forms.py":
        # The production language-teacher compatibility fix predates this
        # release but was not captured in the recorded deployment revision.
        # Accept ONLY the observed, hashed live file and verify that the
        # new file changes just the announcement upload accept attribute.
        if live_bytes is None or hashlib.sha256(live_bytes).hexdigest() != "c7d9ab6325edaf1a1ea8d13b4a439cd54144bbfde2661b43f61630774d1181f2":
            errors.append(f"Unexpected live language-teacher form: {p}")
            continue
        original = b'"accept": "image/jpeg,image/png,image/webp,image/gif"'
        replacement = b'"accept": ".pdf,application/pdf,image/jpeg,image/png,image/webp,image/gif"'
        if live_bytes.count(original) != 1 or content(new/p) != live_bytes.replace(original, replacement, 1):
            errors.append(f"Language-teacher fix would not be preserved: {p}")
            continue
        print("Verified live language-teacher fix; preserving it exactly.")
    elif p.as_posix() == "online_exams/tests.py":
        # The live file is the verified earlier exam test suite. Its fixed
        # November dates and expectation of operator creation access are stale.
        # Replace ONLY that exact source with the reviewed test-only revision:
        # relative dates, a 403 assertion for operator, and multi-PDF coverage.
        if (live_bytes is None or
            hashlib.sha256(live_bytes).hexdigest() != "e62269ecce73c433ffa47adde250c5267d2381213c6b30363e1324e0b6295a68" or
            hashlib.sha256(content(new/p)).hexdigest() != "d4d2b87832402f4ddb395a455f1f4993493dbca53639fb283cc3223a01ea63b5"):
            errors.append(f"Unexpected exam test version: {p}")
            continue
        print("Verified older exam test file; updating tests only.")
    elif live_bytes != content(old/p) or (p not in a and (live/p).exists()):
        errors.append(f"Live file differs from base: {p}")
        continue
    if p.suffix == ".py":
        compile(content(new/p), str(p), "exec")
    if p in a:
        existing.append(p.as_posix())
    else:
        added.append(p.as_posix())
if errors:
    raise SystemExit("Preflight failed; no live changes:\n" + "\n".join(errors))
if not existing or "static/js/multiple-uploads.js" not in added:
    raise SystemExit("Unexpected deployment changes")
for name in existing:
    p = Path(name)
    dest = backup/"files"/p
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(live/p, dest)
(backup/"existing.txt").write_text("\n".join(existing)+"\n")
(backup/"added.txt").write_text("\n".join(added)+"\n")
print("Preflight:", len(existing), "updated,", len(added), "new files")
PY
cp -a "$app/.deployment-revision" "$backup/revision"
cat > "$stage/rsp_mixed_upload_test_settings.py" <<'PY'
from rsp.settings import *
import os
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
MEDIA_ROOT = os.environ["RSP_TEST_MEDIA"]
EXAM_PRIVATE_ROOT = os.environ["RSP_TEST_EXAMS"]
PY
mkdir "$stage/media" "$stage/exams"
echo "===== RUNNING ISOLATED TESTS ====="
(
 cd "$src"
 export PYTHONPATH="$stage:$src" DJANGO_SETTINGS_MODULE=rsp_mixed_upload_test_settings
 export RSP_TEST_MEDIA="$stage/media" RSP_TEST_EXAMS="$stage/exams"
 "$py" manage.py check
 "$py" manage.py makemigrations --check --dry-run
 "$py" manage.py test --noinput
)
django() (
 set -a
 source /etc/rsp/rsp.env
 set +a
 cd "$app"
 export DJANGO_SETTINGS_MODULE=rsp.settings_prod
 "$py" manage.py "$@"
)
# Verify the pre-existing migrations before changing anything.
django showmigrations notifications
django showmigrations notifications | grep -Fq '[X] 0006_announcement_notified_users'
# One manual DB backup as in previous RSP releases. No media duplication.
echo "===== BACKING UP DATABASE ====="
export RSP_DUMP="$backup/database.dump"
django shell -c 'import os, subprocess; from django.db import connection; d=connection.settings_dict; assert "postgresql" in d["ENGINE"]; env=os.environ.copy(); env.update({k:str(v) for k,v in {"PGDATABASE":d["NAME"],"PGUSER":d["USER"],"PGPASSWORD":d["PASSWORD"],"PGHOST":d["HOST"],"PGPORT":d["PORT"]}.items() if v}); subprocess.run(["pg_dump","-Fc","-f",os.environ["RSP_DUMP"]],env=env,check=True)'
(cd "$backup" && sha256sum database.dump > database.sha256 && sha256sum -c database.sha256)
static_root=$(django shell -c 'from django.conf import settings; print(settings.STATIC_ROOT)' | tail -n 1)
test "$static_root" = "$app/staticfiles"
test ! -e "$static_root/js/multiple-uploads.js"
# Retain copies of exactly the served assets this release changes.
for p in content-forms.js teacher-feedback.js; do
 if [[ -f "$static_root/js/$p" ]]; then
   mkdir -p "$backup/served/js"
   cp -a "$static_root/js/$p" "$backup/served/js/$p"
 fi
done
rollback() {
 rc=$?
 trap - ERR
 set +e
 echo "Deployment failed. Restoring from $backup" >&2
 systemctl stop rsp
 # The announcement migration is state-only; reverse its migration record
 # before restoring files. Never restore the whole production database automatically.
 if [[ -f "$app/notifications/migrations/0007_announcement_pdf_or_image.py" ]]; then
   django migrate notifications 0006_announcement_notified_users --noinput
 fi
 while IFS= read -r p; do
   [[ -n $p ]] && cp -a "$backup/files/$p" "$app/$p"
 done < "$backup/existing.txt"
 while IFS= read -r p; do
   [[ -n $p ]] && rm -f -- "$app/$p"
 done < "$backup/added.txt"
 for p in content-forms.js teacher-feedback.js; do
   if [[ -f "$backup/served/js/$p" ]]; then
     cp -a "$backup/served/js/$p" "$static_root/js/$p"
   else
     rm -f -- "$static_root/js/$p"
   fi
 done
 rm -f -- "$static_root/js/multiple-uploads.js"
 cp -a "$backup/revision" "$app/.deployment-revision"
 systemctl start rsp
 systemctl is-active rsp nginx postgresql
 echo "Database backup retained. Review rollback output." >&2
 exit "$rc"
}
trap rollback ERR
echo "===== INSTALLING VERIFIED FILES ====="
systemctl stop rsp
for list in existing added; do
 while IFS= read -r p; do
   [[ -z $p ]] && continue
   (umask 022; mkdir -p "$app/$(dirname "$p")")
   if [[ $list == existing ]]; then
     cat "$src/$p" > "$app/$p"
   else
     install -m 644 "$src/$p" "$app/$p"
   fi
 done < "$backup/$list.txt"
done
service_user=$(systemctl show rsp -p User --value)
if [[ -n $service_user && $service_user != root ]]; then
 for list in existing added; do
  while IFS= read -r p; do
   [[ -z $p ]] && continue
   runuser -u "$service_user" -- test -r "$app/$p"
  done < "$backup/$list.txt"
 done
fi
django check
# The announcement migration alters Django state only, not the database column.
django migrate notifications 0007_announcement_pdf_or_image --noinput
# Only the changed static assets: do not touch unrelated static files.
for p in multiple-uploads.js content-forms.js teacher-feedback.js; do
 (umask 022; mkdir -p "$static_root/js")
 if [[ -f "$static_root/js/$p" ]]; then
   cat "$app/static/js/$p" > "$static_root/js/$p"
 else
   install -m 644 "$app/static/js/$p" "$static_root/js/$p"
 fi
done
systemctl start rsp
for service in rsp nginx postgresql; do systemctl is-active --quiet "$service"; done
curl -fsS --retry 5 --retry-delay 2 --resolve "$host:443:127.0.0.1" "https://$host/accounts/login/" -o /dev/null
# Check the actual Nginx-served source, not merely files on disk.
for p in multiple-uploads.js content-forms.js teacher-feedback.js; do
 curl -fsS --resolve "$host:443:127.0.0.1" "https://$host/static/js/$p?v=$new" -o "$stage/$p"
 cmp "$src/static/js/$p" "$stage/$p"
done
printf '%s\n' "$new" > "$app/.deployment-revision"
trap - ERR
echo "Deployment complete. Backup: $backup"
df -h /
