#!/usr/bin/env python3
"""Fail-closed image inventory and runtime smoke, no external IO."""
from __future__ import annotations

import hashlib
import importlib.metadata as md
import json
import os
import platform
import re
import socket
import subprocess
import tempfile
import sys
from pathlib import Path

ROOT = Path('/opt/dcm-provenance')

def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()

def run(cmd: list[str], timeout: int = 60) -> str:
    return subprocess.check_output(cmd, text=True, stderr=subprocess.STDOUT, timeout=timeout).strip()

def need(ok: bool, reason: str) -> None:
    if not ok:
        raise RuntimeError(reason)

def browser() -> dict:
    # Playwright's only-shell installation intentionally lacks the full Chromium
    # executable path. Hash the actual headless-shell binary, not a wrapper.
    root = Path(os.environ['PLAYWRIGHT_BROWSERS_PATH'])
    binaries = sorted(p for p in root.rglob('*') if p.is_file() and p.name in ('headless_shell', 'chrome-headless-shell') and os.access(p, os.X_OK))
    need(len(binaries) == 1, 'Expected exactly one installed Playwright headless shell')
    binary = binaries[0]
    actual = json.loads(run(['node', '-e', '''const p=require('playwright/package.json');const a=require('axe-core/package.json');console.log(JSON.stringify({playwright:p.version,'axe-core':a.version}));''']))
    return {'node_version':run(['node','--version']), 'packages':actual, 'shell_path':str(binary),'shell_sha256':sha(binary),'shell_version':run([str(binary),'--version'])}

def inventory(role: str) -> dict:
    expected=json.loads((ROOT/'expected-role.json').read_text())
    need(f'{sys.version_info.major}.{sys.version_info.minor}'==expected['python_minor'], 'Wrong Python minor version')
    required=expected['required_versions']
    for key, value in required.items():
        need(md.version(key)==value, f'Version mismatch: {key}')
    for key in expected['required_packages']:
        md.version(key)  # missing distribution aborts
    p = subprocess.run([sys.executable,'-m','pip','check'],capture_output=True,text=True,timeout=60,check=False)
    actual_conflicts = sorted(line for line in (p.stdout+'\n'+p.stderr).splitlines() if line.strip() and line!='No broken requirements found.')
    approved = json.loads((ROOT/'pip-check-allow.json').read_text())
    need(isinstance(approved,list) and all(isinstance(s,str) and s.strip() for s in approved),'Invalid exact pip conflict allowlist')
    need((p.returncode == 0 and not actual_conflicts and not approved) or (p.returncode == 1 and bool(actual_conflicts) and sorted(x.casefold() for x in actual_conflicts) == sorted(x.casefold() for x in approved)), 'Unexpected dependency conflicts (exact allowlist required): ' + repr(actual_conflicts))
    data={'role':role,'python':sys.version,'architecture':platform.machine(),'os':Path('/etc/os-release').read_text(),'distributions':sorted([d.metadata['Name'],d.version] for d in md.distributions()),'os_packages':run(['dpkg-query','-W','-f=${Package}=${Version}\\n']), 'lock_sha256':sha(ROOT/'requirements.lock'),'expected_role_sha256':sha(ROOT/'expected-role.json'),'pip_check_approved_conflicts':actual_conflicts}
    if role=='ha':
        need(os.environ.get('NODE_PATH')=='/opt/dcm-browser/node_modules','Wrong Node package path')
        data['browser']=browser()
        for package,value in expected['required_node'].items():
            need(isinstance(value,str) and bool(value),'Node version not pinned by staging')
            need(data['browser']['packages'][package]==value,f'Node package mismatch: {package}')
        need(isinstance(expected.get('node_version'),str) and data['browser']['node_version']==expected['node_version'],'Node version not pinned or mismatch')
        data['node_lock_sha256']=sha(Path('/opt/dcm-browser/package-lock.json'))
    return data

def smoke(role: str) -> dict:
    need(os.geteuid()!=0,'Lab preflight may not run as root')
    interfaces=sorted(name for _,name in socket.if_nameindex())
    need(interfaces==['lo'],'Network isolation unavailable; loopback-only required')
    need(not Path('/config').exists(),'Unexpected /config mount or path')
    # Runtime output directories must be isolated from source/config. No credentials
    # should exist in the image; controller validates mount allowlist on host.
    need(not any(k in os.environ for k in ('GITHUB_TOKEN','GH_TOKEN','HOME_ASSISTANT_TOKEN','HA_TOKEN','HASS_TOKEN','MQTT_PASSWORD','ONECTA_TOKEN','OPENAI_API_KEY','ANTHROPIC_API_KEY')),'Unexpected credential environment variable')
    if role=='ha':
        import homeassistant.components.logger  # preloads HA's alias as in CI
        import pytest, hypothesis, aiosqlite, daikin_onecta  # noqa:F401
        # A real fixture-backed pytest test is mandatory: mere imports or package
        # metadata do not establish compatibility of the Home Assistant fixture.
        import pytest_homeassistant_custom_component.plugins  # noqa:F401
        with tempfile.TemporaryDirectory(prefix='dcm-fixture-') as tmp:
            root=Path(tmp); test=root/'test_ha_runtime.py'
            test.write_text('def test_runtime_hass(hass, tmp_path):\n    hass.config.config_dir = str(tmp_path)\n    assert hass is not None\n')
            proc=subprocess.run([sys.executable,'-m','pytest','-q','-o','asyncio_mode=auto','-p','no:cacheprovider','--basetemp',str(root/'test-tmp'),str(test)],cwd=root,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=90,check=False)
            if proc.returncode != 0:
                print(proc.stdout[-12000:], file=sys.stderr)
                raise RuntimeError(f'HA fixture pytest smoke failed with exit {proc.returncode}')
            need('1 passed' in proc.stdout,'HA fixture pytest smoke did not report a passing test')
        # Real headless browser, synthetic HTML, no network, axe executable actually used.
        code="""const {chromium}=require('playwright'),axe=require('axe-core');(async()=>{const b=await chromium.launch();try {const page=await b.newPage();await page.route('**/*',r=>r.abort());await page.setContent('<html lang="en"><head><title>Lab</title></head><body><main><h1>Lab</h1><button>Test</button></main></body></html>');await page.addScriptTag({content:axe.source});const a=await page.evaluate(()=>axe.run());if(a.violations.length)throw Error('axe smoke failed');if(await page.getByRole('button',{name:'Test'}).count()!==1)throw Error('browser fixture failed');console.log(JSON.stringify({browser:b.version(),axeViolations:a.violations.length}));}finally{await b.close();}})().catch(e=>{console.error(e);process.exit(1);});"""
        return {'interfaces':interfaces,'browser_axe':json.loads(run(['node','-e',code],timeout=45)),'pytest':pytest.__version__,'ha_fixture':'passed','ha_version':md.version('homeassistant')}
    if role=='solver':
        # Real native HiGHS/CVXPY runtime smoke, not an EMHASS seasonal qualification.
        import cvxpy as cp
        from emhass.optimization import Optimization  # noqa:F401
        x=cp.Variable(); problem=cp.Problem(cp.Minimize(x),[x>=1]); result=problem.solve(solver='HIGHS')
        need(problem.status=='optimal' and abs(result-1)<1e-6,'HiGHS smoke failed')
        return {'interfaces':interfaces,'highs_status':problem.status,'objective':float(result),'emhass_import':True}
    return {'interfaces':interfaces,'ruff':run(['ruff','--version']),'mypy':run(['mypy','--version']),'bandit':run(['bandit','--version']),'mutmut_distribution':md.version('mutmut'),'pip_audit_distribution':md.version('pip-audit')}

def main() -> None:
    mode,role=sys.argv[1:]
    need(mode in ('build-inventory','runtime') and role in ('ha','solver','tools'),'Invalid mode/role')
    actual=inventory(role)
    if mode=='runtime':
        need(actual==json.loads((ROOT/'inventory.json').read_text()),'Image inventory changed since build')
        # The same immutable image digest is checked by the host; tool tests are
        # additional evidence, not a substitute for image verification.
        actual={'role':role,'inventory_sha256':sha(ROOT/'inventory.json'),'smoke':smoke(role)}
    print(json.dumps(actual,sort_keys=True,indent=2))
if __name__=='__main__':main()
