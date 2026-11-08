"""Package, extract, build and test in a fresh directory; optionally run two QNX smoke experiments.

Reuses installed external tools and the configured VM. Does not claim independent-machine validation.
Keeps the archive, fresh checkout, logs and every native run; never deletes old work.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
import traceback
from urllib.error import URLError
from urllib.request import urlopen

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'host'))
from package_source import package, extract


def main():
    home=Path.home()
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdp',type=Path,default=home/'qnx800')
    parser.add_argument('--cmake',type=Path,default=home/'QNXProjects/tools/cmake-4.4.5-windows-x86_64/bin/cmake.exe')
    parser.add_argument('--ninja',type=Path,default=home/'QNXProjects/tools/ninja-1.13.2/ninja.exe')
    parser.add_argument('--node',type=Path,default=Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'nodejs/node.exe')
    parser.add_argument('--target',help='Run a temperature service and hardened stall on this existing QNX IPv4 target')
    parser.add_argument('--key',type=Path,default=home/'.ssh/faultlab_qnx_ed25519')
    parser.add_argument('--known-hosts',type=Path,default=home/'QNXProjects/targets/vmware-qnx800-x86_64/local/ssh-ident')
    parser.add_argument('--dashboard-port',type=int,default=8765,help='Existing main dashboard; must be idle before native tests')
    args=parser.parse_args()
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    batch=ROOT/'artifacts'/('clean-source-'+stamp);batch.mkdir()
    fresh=batch/'FaultLab-source'
    result={'schema_version':1,'verdict':'INCONCLUSIVE','scope':'fresh source, existing host toolchain and VM',
            'checks':[],'runs':{},'fresh_directory':str(fresh)}
    flags={'creationflags':getattr(subprocess,'CREATE_NO_WINDOW',0)}
    ps=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    server=None;logs=[]
    def save(): (batch/'report.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    def check(name,ok,**detail):
        result['checks'].append(dict(name=name,verdict='PASS' if ok else 'FAIL',**detail));save()
        print(name+': '+result['checks'][-1]['verdict'],flush=True)
        if not ok: raise AssertionError(name)
    def execute(name,argv,timeout=90):
        with (batch/(name+'.log')).open('w',encoding='utf-8') as log:
            completed=subprocess.run([str(a) for a in argv],cwd=fresh,stdout=log,stderr=subprocess.STDOUT,
                                     timeout=timeout,**flags)
        return completed.returncode
    def powershell(script,*argv):
        return [ps,'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',fresh/'scripts'/script,*argv]
    def api(port,path):
        with urlopen(f'http://127.0.0.1:{port}'+path,timeout=5) as response: return json.load(response)
    def main_idle():
        health=api(args.dashboard_port,'/api/health')
        if health['active_run'] or health['recoverable_runs']: raise RuntimeError('The main dashboard has an active or recoverable run')
        target=api(args.dashboard_port,'/api/target')
        if target['address']!=args.target or target.get('start_allowed') is not True: raise RuntimeError('The main dashboard target is not ready')
    try:
        archive=batch/'FaultLab-source.zip'
        summary=package(ROOT,archive)
        archive.with_suffix('.zip.sha256').write_text(summary['sha256']+'  '+archive.name+'\n',encoding='ascii')
        check('source_package_integrity',extract(archive,fresh)==summary,**summary)
        check('no_old_build_or_local_state',not any((fresh/name).exists() for name in ['build','artifacts','.local','.git','.ssh']))
        spaced=batch/'Source with spaces'
        extract(archive,spaced)
        rejected=execute('space-path-check',[ps,'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',
                         spaced/'scripts/build.ps1','-SdpPath',args.sdp,'-CMakePath',args.cmake,'-NinjaPath',args.ninja])
        check('unsupported_space_path_rejected_early',rejected!=0 and not (spaced/'build').exists() and
              'QNX Windows builds require paths without whitespace' in (batch/'space-path-check.log').read_text(encoding='utf-8'))
        setup=[sys.executable,fresh/'host/setup_check.py','--sdp',args.sdp,'--cmake',args.cmake,'--ninja',args.ninja,
               '--node',args.node,'--with-tests','--output',batch/'setup.json']
        if args.target: main_idle();setup+=['--target',args.target,'--key',args.key,'--known-hosts',args.known_hosts]
        check('fresh_setup_diagnostics',execute('setup',setup)==0)
        check('fresh_qnx_build',execute('build',powershell('build.ps1','-SdpPath',args.sdp,'-CMakePath',args.cmake,'-NinjaPath',args.ninja))==0)
        cache=(fresh/'build/qnx-x86_64/CMakeCache.txt').read_text(encoding='utf-8')
        check('cmake_uses_fresh_source',f'CMAKE_HOME_DIRECTORY:INTERNAL={fresh.as_posix()}' in cache)
        check('fresh_host_tests',execute('host-tests',[sys.executable,'-m','unittest','discover','-s','tests','-p','test_*.py'])==0)
        check('fresh_frontend_tests',execute('frontend-tests',[args.node,'--test',*sorted((fresh/'tests').glob('ui-*.test.cjs'))])==0)
        if args.target:
            for label,script,extra in [('temperature','run-service.ps1',['-Service','temperature-alarm-v1','-Iterations','3']),
                                       ('conveyor','run-conveyor.ps1',['-Hook','after','-Profile','hardened'])]:
                main_idle()
                run_id='clean-'+label+'-'+stamp;result['runs'][label]=run_id;save()
                code=execute(label,powershell(script,'-NoBuild','-SdpPath',args.sdp,'-TargetAddress',args.target,
                             '-KeyPath',args.key,'-KnownHostsPath',args.known_hosts,'-PythonPath',sys.executable,
                             '-RunId',run_id,*extra),timeout=90)
                report=json.loads((fresh/'artifacts'/run_id/'report.json').read_text(encoding='utf-8-sig'))
                check('fresh_native_'+label,code==0 and report['verdict']=='PASS',run_id=run_id,metrics=report.get('metrics',{}))
                manifest=json.loads((fresh/'artifacts'/run_id/'manifest.json').read_text(encoding='utf-8-sig'))
                matched=all(hashlib.sha256((fresh/'build/qnx-x86_64'/entry.get('build_file',entry['file'])).read_bytes()).hexdigest()==entry['sha256'] for entry in manifest['binaries'])
                check(label+'_uses_fresh_binaries',matched)
        # A separate local server reads only the fresh directory. It is closed
        # below; the user's main dashboard process is never stopped or changed.
        with socket.socket() as sock: sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        stdout=(batch/'workbench.stdout.log').open('w',encoding='utf-8');logs.append(stdout)
        stderr=(batch/'workbench.stderr.log').open('w',encoding='utf-8');logs.append(stderr)
        server=subprocess.Popen([sys.executable,str(fresh/'host/workbench.py'),'--port',str(port),
                                 '--target',args.target or '127.0.0.1','--key',str(args.key),'--known-hosts',str(args.known_hosts),'--sdp',str(args.sdp)],
                                cwd=fresh,stdout=stdout,stderr=stderr,**flags)
        for _ in range(40):
            try:
                if api(port,'/api/health')['ok']:break
            except (URLError,OSError): pass
            if server.poll() is not None:raise RuntimeError('Fresh workbench exited')
            time.sleep(.25)
        else: raise TimeoutError('Fresh workbench startup')
        for url,name in [('/','index.html'),('/app.js','app.js'),('/model.js','model.js'),('/service-model.js','service-model.js'),('/style.css','style.css')]:
            with urlopen(f'http://127.0.0.1:{port}'+url,timeout=5) as response: content=response.read()
            check('fresh_http_'+name,content==(fresh/'ui'/name).read_bytes())
        history=api(port,'/api/runs')
        check('fresh_history_is_isolated',{row['run_id'] for row in history}==set(result['runs'].values()))
        for label,run_id in result['runs'].items():
            detail=api(port,'/api/runs/'+run_id)
            check('fresh_saved_'+label,detail['report']['verdict']=='PASS' and detail['mode']=='replay')
        result['verdict']='PASS'
    except Exception:
        result['verdict']='FAIL';result['error']=traceback.format_exc();print(result['error'],flush=True)
    finally:
        if server is not None:
            server.terminate()
            try:server.wait(timeout=10)
            except subprocess.TimeoutExpired:server.kill();server.wait(timeout=10)
        for log in logs:log.close()
        save();print(result['verdict']+': '+str(batch),flush=True)
    return 0 if result['verdict']=='PASS' else 1


if __name__=='__main__': raise SystemExit(main())
