#!/usr/bin/env bash
# Deploy only from the verified deployed mixed-upload revision. No schema changes.
# Usage: sudo bash this-script TARGET_SHA
set -Eeuo pipefail
umask 077
export PYTHONDONTWRITEBYTECODE=1
app=/srv/rsp
base=e9845a86d0bfd8bf3722d87a897f71531bcac7a6
new=${1:?target revision required}
py=$app/venv/bin/python
host=rsp.roshangaran-elementary.com
[[ $EUID -eq 0 && $new =~ ^[0-9a-f]{40}$ && $new != "$base" ]]
exec 9>/run/lock/rsp-deploy.lock
flock -n 9 || { echo "Another deployment is running."; exit 1; }
cd "$app"
test "$(cat .deployment-revision)" = "$base"
test -x "$py"
for service in rsp nginx postgresql; do systemctl is-active --quiet "$service"; done
nginx -t
echo "===== CHECKING LIVE FILES (before download) ====="
# The two messaging files on production predate the teacher contact chooser.
# Their complete diffs and exact SHA-256 digests were verified on 2026-12-18.
# The reviewed replacement restores the scoped chooser, preserves operator
# restrictions and supports the new inbox. No other checksum is relaxed.
sha256sum -c --quiet <<'LIVE_HASHES'
06c1681352a5965b15da7a592559c3c648562e95c8c54974d9317a1a4a4630ed  accounts/views.py
2158cabe3375fef630c5661be44586dc53bcccfc5fbca4e0fe2f95e9d551cac7  assignments/forms.py
06da48b3c7cdd16ab52426bbd2251efdcc0f4f3159d4bd9755592d7639a0c887  assignments/models.py
c32465a9ef3cae30b5f0082b2f8559270432e77e0b1b59663fbeb89b8bef995f  assignments/templates/assignments/student_assignment_list.html
6487c6648cbc71dfd752a248188e367c4091ab27870c1c85d87ac529b142b1b3  assignments/templates/assignments/submissions.html
50168a5ea1f7c5a01e2c45d0333c2ff83093d653c22b1b860c5fa5af927900f1  assignments/templates/assignments/submit_assignment.html
03702a2d14545c32197b076af66aef61a17d8871c37f0ec726b449b190c88eb1  assignments/views.py
fbf0a81d54aa64ba0bf01b64eda17cc20bd3e8f2b61f8dd34d0d4c9d6983d9b0  dashboard/tests_management_features.py
be6796059595253af310b24450f380e9602cd41c260897ac8d481020d1bd250d  language_unit/models.py
53d4d595322bfbb9ee02b27a2193d0d14336df25059efb0f70b85ed38891978e  language_unit/templates/language_unit/student_dashboard.html
7e793560542b7e6a1884f4ad6bb05ff3b5db68e95029f783b2fbc8d46da1f4dc  language_unit/templates/language_unit/submissions.html
714d612bbb215fd1dffaed52a145de67a72f60741345ed0f8cacf58a09b6f038  language_unit/views.py
8c81653cb43be01e7be526354e7966304ac274a4f879b3db1d8c6a358dd84833  messaging/forms.py
da62027f93e6f13c345d94ceb4214160c7a9b66783cbb3d4ef0d6c15ff92a099  messaging/templates/messaging/chat.html
8039c40df7ec4602d9f2723d7108664efbf9a319b9a66d395e75a67719e82e3a  messaging/templates/messaging/conversation_list.html
e566703f66b3379027de8445364be8be830ace7edad8d180075611b1b553f09c  messaging/templates/messaging/user_list.html
d573dec24909ce5daa307f43a7879c325c40e99b52d3ecccab3e984699ee3f2d  messaging/views.py
LIVE_HASHES
mapfile -t existing <<'EXISTING'
accounts/views.py
assignments/forms.py
assignments/models.py
assignments/templates/assignments/student_assignment_list.html
assignments/templates/assignments/submissions.html
assignments/templates/assignments/submit_assignment.html
assignments/views.py
dashboard/tests_management_features.py
language_unit/models.py
language_unit/templates/language_unit/student_dashboard.html
language_unit/templates/language_unit/submissions.html
language_unit/views.py
messaging/forms.py
messaging/templates/messaging/chat.html
messaging/templates/messaging/conversation_list.html
messaging/templates/messaging/user_list.html
messaging/views.py
EXISTING
mapfile -t added <<'ADDED'
core/submission_answers.py
core/test_submission_replacement.py
messaging/templates/messaging/chat_thread.html
messaging/templates/messaging/conversation_row.html
messaging/templates/messaging/conversation_rows.html
messaging/test_inbox.py
static/css/messaging-inbox.css
static/js/messaging-inbox.js
ADDED
for path in "${added[@]}"; do
    if [[ -e "$app/$path" || -L "$app/$path" ]]; then
        echo "Unexpected live path: $path" >&2
        exit 1
    fi
done
stage=$(mktemp -d /tmp/rsp-response-inbox-XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
src=$stage/source
mkdir "$src"
echo "===== DOWNLOADING RELEASE ====="
curl -fL --retry 3 --connect-timeout 20 --max-time 180     "https://api.github.com/repos/nikki-ad/rsp/tarball/$new" -o "$stage/source.tar.gz"
tar -xzf "$stage/source.tar.gz" --strip-components=1 -C "$src"
echo "===== VERIFYING RELEASE ====="
(cd "$src"; sha256sum -c --quiet <<'NEW_HASHES'
03949e1d53c5466a4895f4793791eba0dd84c61dfe90678b69e8012bc63ea6ae  accounts/views.py
41427aec55de509973579e47ef0a142accd29d8ad051cbac4db975dfee069a5b  assignments/forms.py
ab215c88013a7fda1d37a37b7b0f8bdb0ffabef987efdda64cddcf1b1cc6fd5c  assignments/models.py
3f0333beabec30086790952c4cc59e950a2c9cfa231ade050586556662d2c9cc  assignments/templates/assignments/student_assignment_list.html
521b21949598582082764278f13d553d0054f60f56f650e29bb14af774ef9f7f  assignments/templates/assignments/submissions.html
689d5686be96e99e0baa3d66c8c406fad7f64524d44ed7ce5faeb1e1e5241075  assignments/templates/assignments/submit_assignment.html
67ebd329d492fc1a0b71a2b88e7b2c3c1ba2b6ee085b442efb6628c4aa0f8cb8  assignments/views.py
24d37e2baf7ecdfa3bef77700c454ccf9498e32543f1ec083e78b1259adb2cb8  core/submission_answers.py
610ee5327669b256af3f2ec4912e79a0ba8857b2dbc8a5c5bd4ebd0911087457  core/test_submission_replacement.py
f5998f57128ac2633682396df90ce2454c9156694dd323fa3b3f658551e8c8b0  dashboard/tests_management_features.py
a67ed8d8119cc8e664727be5e74c3bb4b6c6cc5fab0068abb32738bdbdd34b46  language_unit/models.py
7953f4e28da0fd596bc2cd9927f4b62c74189a484158df50a6b94250ac5e1116  language_unit/templates/language_unit/student_dashboard.html
c7e6133ff6ff0ec6ca50265395acf27391d364dc99bfe294a15bd8190366b707  language_unit/templates/language_unit/submissions.html
6fe653838361d846e0f3ed0eea51b32ba874de6ecdd178616517856b6defa32c  language_unit/views.py
6143ea012f270e300c7433a4238cc74793f416ee7e5c75f2b604baf6007e5a38  messaging/forms.py
75d5b997dd5e3f2f76fb53eb40e432ebe9f3a215a013efc2a8128b65576a8a44  messaging/templates/messaging/chat.html
257a70bac1d0930e8492cd34cd27b9a68c338ce05dc0f8a7a33c70ff415b44cd  messaging/templates/messaging/chat_thread.html
60acca4a4aaaaa36f820a86c30cd38f47eba5d9fb0cbcae25098a9383601e877  messaging/templates/messaging/conversation_list.html
c488b3639405ad0ffd931264ef91f2165d133554ddca50982b225e911bd7c853  messaging/templates/messaging/conversation_row.html
8bcb178278a4da9531474632e379664adc8225a2f8699f4dd0b38408f299fed4  messaging/templates/messaging/conversation_rows.html
6cd49cbfacc9dfe1ca2df0e775d26232f4581d8c8468db6bc847e0a13a5518e0  messaging/templates/messaging/user_list.html
cfaf013b114cd9bdacf29eefe7f6356c13b16ccd7079df972141ac7f00813257  messaging/test_inbox.py
3c4734b16eac70f348fdd23466e2e340790fa29675507106dbc6eebfecb02580  messaging/views.py
7eb1d6ceb9c3e92b8f1598889098aef0e2178996aa122dbad811a8b608539c4c  static/css/messaging-inbox.css
6f8a4a754526416f05b07ba6287cea5ce213b9563f9c79e3d252c2dad8f9548d  static/js/messaging-inbox.js
NEW_HASHES
)
cat > "$stage/rsp_release_test_settings.py" <<'PYTHON'
from rsp.settings import *
import os
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
MEDIA_ROOT = os.environ["RSP_TEST_MEDIA"]
EXAM_PRIVATE_ROOT = os.environ["RSP_TEST_EXAMS"]
PYTHON
mkdir "$stage/media" "$stage/exams"
echo "===== RUNNING ISOLATED TESTS ====="
(
    cd "$src"
    export PYTHONPATH="$stage:$src" DJANGO_SETTINGS_MODULE=rsp_release_test_settings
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
django check
django migrate --check
static_root=$(django shell -c 'from django.conf import settings; print(settings.STATIC_ROOT)' | tail -n 1)
test "$static_root" = "$app/staticfiles"
assets=(css/messaging-inbox.css js/messaging-inbox.js)
for path in "${assets[@]}"; do test ! -e "$static_root/$path"; done
backup=$(mktemp -d /srv/rsp-backups/response-inbox-XXXXXXXX)
cp -a "$app/.deployment-revision" "$backup/revision"
for path in "${existing[@]}"; do
    mkdir -p "$backup/files/$(dirname "$path")"
    cp -a "$app/$path" "$backup/files/$path"
done
printf '%s\n' "${existing[@]}" > "$backup/existing.txt"
printf '%s\n' "${added[@]}" > "$backup/added.txt"
echo "===== BACKING UP DATABASE ====="
export RSP_DUMP="$backup/database.dump"
django shell -c 'import os, subprocess; from django.db import connection; d=connection.settings_dict; assert "postgresql" in d["ENGINE"]; env=os.environ.copy(); env.update({k:str(v) for k,v in {"PGDATABASE":d["NAME"],"PGUSER":d["USER"],"PGPASSWORD":d["PASSWORD"],"PGHOST":d["HOST"],"PGPORT":d["PORT"]}.items() if v}); subprocess.run(["pg_dump","-Fc","-f",os.environ["RSP_DUMP"]],env=env,check=True)'
(cd "$backup" && sha256sum database.dump > database.sha256 && sha256sum -c database.sha256)

rollback() {
    rc=$?
    trap - ERR
    set +e
    echo "Deployment failed. Restoring from $backup" >&2
    systemctl stop rsp
    for path in "${existing[@]}"; do cp -a "$backup/files/$path" "$app/$path"; done
    for path in "${added[@]}"; do rm -f -- "$app/$path"; done
    for path in "${assets[@]}"; do rm -f -- "$static_root/$path"; done
    cp -a "$backup/revision" "$app/.deployment-revision"
    systemctl start rsp
    systemctl is-active rsp nginx postgresql
    exit "$rc"
}
trap rollback ERR
echo "===== INSTALLING VERIFIED FILES ====="
systemctl stop rsp
for path in "${existing[@]}"; do cat "$src/$path" > "$app/$path"; done
for path in "${added[@]}"; do
    (umask 022; mkdir -p "$app/$(dirname "$path")")
    install -m 644 "$src/$path" "$app/$path"
done
for path in "${assets[@]}"; do
    (umask 022; mkdir -p "$static_root/$(dirname "$path")")
    install -m 644 "$app/static/$path" "$static_root/$path"
done
service_user=$(systemctl show rsp -p User --value)
if [[ -n $service_user && $service_user != root ]]; then
    for path in "${existing[@]}" "${added[@]}"; do runuser -u "$service_user" -- test -r "$app/$path"; done
fi
django check
systemctl start rsp
for service in rsp nginx postgresql; do systemctl is-active --quiet "$service"; done
curl -fsS --retry 6 --retry-delay 2 --retry-connrefused --connect-timeout 5 --max-time 15     --resolve "$host:443:127.0.0.1" "https://$host/accounts/login/" -o /dev/null
for path in "${assets[@]}"; do
    curl -fsS --connect-timeout 5 --max-time 15 --resolve "$host:443:127.0.0.1"         "https://$host/static/$path?v=$new" -o "$stage/served"
    cmp "$src/static/$path" "$stage/served"
done
printf '%s\n' "$new" > "$app/.deployment-revision"
trap - ERR
echo "Deployment complete. Backup: $backup"
systemctl is-active rsp nginx postgresql
cat "$app/.deployment-revision"
df -h /
