#!/usr/bin/env bash
# One-off hosted build. Public package inputs only. No HA history, config, or tokens.
set -euo pipefail
role=${1:?ha|solver|tools}
[[ "$role" =~ ^(ha|solver|tools)$ ]]
root=$(cd "$(dirname "$0")" && pwd)
stage="${RUNNER_TEMP:?}/dcm-runtime-$role"
evidence="$root/evidence-$role"
test ! -e "$stage"
mkdir -p "$stage" "$evidence"
avail=$(df -Pm "$RUNNER_TEMP" | awk 'NR==2{print $4}')
mem=$(awk '/^MemAvailable:/{print int($2/1024)}' /proc/meminfo)
echo "Available runner disk ${avail} MiB, RAM ${mem} MiB"
((avail>=12288 && mem>=4096))
python3 - "$root" "$role" "$stage" "$evidence" <<'PY'
import hashlib,json,pathlib,shutil,sys,urllib.request,urllib.parse
root,role,stage,evidence=pathlib.Path(sys.argv[1]),sys.argv[2],pathlib.Path(sys.argv[3]),pathlib.Path(sys.argv[4])
p=json.loads((root/'verified-inputs.json').read_text())
lock=(root/'locks'/f'{role}.lock').read_bytes()
assert hashlib.sha256(lock).hexdigest()==p['candidate_locks'][role]
shutil.copytree(root/'recipe'/role,stage,dirs_exist_ok=True);shutil.copy(root/'recipe/preflight.py',stage/'preflight.py')
(stage/'requirements.lock').write_bytes(lock)
for name in ['wheelhouse','source','builder']:
 (stage/name).mkdir()
def fetch(name,version,filename,sha,dest):
 url=f'https://pypi.org/pypi/{name}/{version}/json'
 with urllib.request.urlopen(url,timeout=30) as r:d=json.load(r)
 a=[x for x in d['urls'] if x['filename']==filename and x['digests']['sha256']==sha]
 assert len(a)==1 and urllib.parse.urlparse(a[0]['url']).scheme=='https' and urllib.parse.urlparse(a[0]['url']).hostname=='files.pythonhosted.org'
 with urllib.request.urlopen(a[0]['url'],timeout=60) as r:data=r.read()
 assert hashlib.sha256(data).hexdigest()==sha
 (dest/filename).write_bytes(data)
 print('Verified reviewed public artifact',filename,sha)
needed={k:v for k,v in p['source_wheels'].items() if role in v['roles']}
if needed:
 for name,w in p['builder_wheels'].items():fetch(name,w['version'],w['filename'],w['sha256'],stage/'builder')
 for name,w in needed.items():fetch(name,w['version'],w['filename'],w['sdist_sha256'],stage/'source')
(evidence/'verified-inputs.json').write_text(json.dumps(p,indent=2)+'\n')
PY
base=$(python3 -c 'import json,sys; p=json.load(open(sys.argv[1])); print(p["base_refs"]["solver" if sys.argv[2]=="solver" else "ha"])' "$root/verified-inputs.json" "$role")
node=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["base_refs"]["node"])' "$root/verified-inputs.json")
docker pull --platform linux/amd64 "$base"
test "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$base")" = linux/amd64
docker image inspect "$base" > "$evidence/base.inspect.json"
if find "$stage/source" -maxdepth 1 -name '*.tar.gz' | grep -q .; then
 docker run --rm --platform linux/amd64 --network none --read-only --cap-drop ALL --security-opt no-new-privileges --user "$(id -u):$(id -g)" --tmpfs /tmp:rw,nosuid,nodev,size=512m --memory=1g --cpus=1 -e HOME=/tmp -e PIP_NO_INDEX=1 -e PIP_DISABLE_PIP_VERSION_CHECK=1 -e SOURCE_DATE_EPOCH=1798560000 -v "$stage/builder:/builder:ro" -v "$stage/source:/source:ro" -v "$stage/wheelhouse:/wheelhouse:rw" "$base" sh -ec '
 python -m venv /tmp/wheelbuild
 /tmp/wheelbuild/bin/python -m pip install --no-index --no-deps /builder/*.whl
 /tmp/wheelbuild/bin/python -m pip wheel --no-deps --no-build-isolation --no-index --wheel-dir /wheelhouse /source/*.tar.gz
 '
fi
python3 - "$root" "$role" "$stage" "$evidence" <<'PY'
import hashlib,json,pathlib,sys,zipfile,email
root,role,stage,evidence=pathlib.Path(sys.argv[1]),sys.argv[2],pathlib.Path(sys.argv[3]),pathlib.Path(sys.argv[4])
p=json.loads((root/'verified-inputs.json').read_text());lock=(stage/'requirements.lock').read_text();receipts=[]
for name,v in p['source_wheels'].items():
 if role not in v['roles']:continue
 ws=list((stage/'wheelhouse').glob(name.replace('-','_')+'-'+v['version']+'-*.whl'));assert len(ws)==1 and ws[0].name.endswith('none-any.whl')
 wheel=ws[0]
 with zipfile.ZipFile(wheel) as z:
  m=[x for x in z.namelist() if x.endswith('.dist-info/METADATA')];assert len(m)==1
  d=email.message_from_bytes(z.read(m[0]));assert d['Name'].lower().replace('_','-')==name and d['Version']==v['version']
 digest=hashlib.sha256(wheel.read_bytes()).hexdigest();old=v['candidate_wheel_sha256'];assert lock.count(old)==1
 lock=lock.replace(old,digest);receipts.append({'name':name,'version':v['version'],'source_sha256':v['sdist_sha256'],'wheel_sha256':digest,'filename':wheel.name})
(stage/'requirements.lock').write_text(lock)
(evidence/'source-wheel-receipts.json').write_text(json.dumps(receipts,indent=2)+'\n')
PY
# Every other distribution hash stays identical to the reviewed lock. Only the two
# reviewed pure-Python source wheels may have a new hash from the exact base build.
docker run --rm --platform linux/amd64 --network bridge --cap-drop ALL --security-opt no-new-privileges --user "$(id -u):$(id -g)" -e HOME=/tmp -e PIP_DISABLE_PIP_VERSION_CHECK=1 -v "$stage:/stage:rw" -w /stage "$base" python -m pip download --only-binary=:all: --require-hashes --no-deps --no-cache-dir --index-url https://pypi.org/simple --find-links=/stage/wheelhouse --dest wheelhouse -r requirements.lock
if [[ "$role" == ha ]]; then
 docker pull --platform linux/amd64 "$node"
 test "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$node")" = linux/amd64
 docker image inspect "$node" > "$evidence/node.inspect.json"
 printf '%s\n' '{"name":"dcm-browser-lab","version":"1.0.0","private":true,"dependencies":{"playwright":"1.62.1","axe-core":"4.14.1"}}' > "$stage/package.json"
 docker run --rm --platform linux/amd64 --network bridge --cap-drop ALL --security-opt no-new-privileges --user "$(id -u):$(id -g)" -e HOME=/tmp -e npm_config_cache=/tmp/npm-cache -v "$stage:/stage:rw" -w /stage "$node" npm install --package-lock-only --ignore-scripts --registry=https://registry.npmjs.org/
 python3 - "$stage" <<'PY'
import json,pathlib,sys
p=pathlib.Path(sys.argv[1]);d=json.loads((p/'package-lock.json').read_text());q=d['packages'];assert q['']['dependencies']=={'playwright':'1.62.1','axe-core':'4.14.1'}
for k,v in q.items():
 if k: assert v.get('integrity','').startswith('sha512-') and v.get('resolved','').startswith('https://registry.npmjs.org/'),k
PY
fi
# Explicitly record the complete staged inputs and exact hashes before build.
(cd "$stage"; find . -type f -print0 | sort -z | xargs -0 sha256sum) > "$evidence/reviewed-inputs.sha256"
(cd "$stage"; sha256sum -c "$evidence/reviewed-inputs.sha256" >/dev/null)
cp "$stage/requirements.lock" "$evidence/final-requirements.lock"
cp "$stage/expected-role.json" "$stage/pip-check-allow.json" "$evidence/"
if [[ "$role" == ha ]]; then cp "$stage/package-lock.json" "$evidence/"; fi
# Available RAM before/during build is a runner-wide observation, not container RSS.
awk '/^MemAvailable:/{print $2}' /proc/meminfo > "$evidence/build-memavailable-kib.txt"
sample() { while true; do awk '/^MemAvailable:/{print $2}' /proc/meminfo >> "$evidence/build-memavailable-kib.txt"; sleep 3; done; }
sample & sampler=$!
trap 'kill "$sampler" 2>/dev/null || true' EXIT
opts=(); [[ "$role" != ha ]] || opts=(--build-arg "NODE_BASE=$node")
DOCKER_BUILDKIT=1 docker build --platform linux/amd64 --build-arg "PYTHON_BASE=$base" "${opts[@]}" --label "org.opencontainers.image.source=https://github.com/elRadix/daikin_cycle_ml" --tag "dcm-lab-$role:compat-20261229" --iidfile "$evidence/image.iid" "$stage"
kill "$sampler" 2>/dev/null || true
wait "$sampler" 2>/dev/null || true
trap - EXIT
id=$(cat "$evidence/image.iid")
[[ "$id" =~ ^sha256:[0-9a-f]{64}$ ]]
test "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$id")" = linux/amd64
test "$(docker image inspect --format '{{index .Config.Labels "org.elradix.dcm.lab.role"}}' "$id")" = "$role"
docker image inspect "$id" > "$evidence/image.inspect.json"
# Actual isolated offline runtime smoke; this is not physical DCM qualification.
docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,size=512m --shm-size=256m --cpus=1 --memory=1536m --pids-limit=256 "$id" /opt/dcm-provenance/preflight.py runtime "$role" > "$evidence/runtime-smoke.json"
docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges "$id" -c 'from pathlib import Path;print(Path("/opt/dcm-provenance/inventory.json").read_text())' > "$evidence/inventory.json"
printf 'Verified %s image %s and isolated runtime smoke\n' "$role" "$id"
