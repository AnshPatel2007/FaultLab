"""Diagnose a Windows/QNX development setup without installing software or changing the VM."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]


def build_paths(*paths):
    for path in paths:
        if any(c.isspace() for c in str(Path(path).resolve())):
            raise ValueError('QNX Windows builds require paths without whitespace; use C:/Work/FaultLab and a no-space SDK root')
    return 'Source and SDK paths contain no whitespace'


def version(text):
    match=re.search(r'(?<![\d.])v?(\d+)\.(\d+)(?:\.(\d+))?',text)
    if not match: raise ValueError('Could not read tool version')
    return tuple(int(p or 0) for p in match.groups())


def target_facts(text):
    lines=text.splitlines()
    if len(lines)<5 or lines[0]!='QNX' or not lines[1].startswith('8.') or lines[2]!='x86_64' or lines[3]!='0':
        raise ValueError('Expected a QNX 8 x86_64 development target with root access')
    for line in lines[4:]:
        fields=line.split()
        if len(fields)>=6 and fields[-1].rstrip('/')=='/data' and fields[3].isdigit():
            free=int(fields[3])
            if free<8192: raise ValueError(f'Only {free} KiB free on /data; at least 8192 KiB is required before deployment')
            matches=re.findall(r'^\s*Files\s*:\s*\d+\s+total\s+(\d+)\s+avail\s*$',text,re.M)
            if len(matches)!=1: raise ValueError('Could not verify free file entries on /data')
            files=int(matches[0])
            if files<32: raise ValueError(f'Only {files} free file entries on /data; at least 32 required before deployment')
            return dict(release=lines[1],architecture=lines[2],free_kib=free,free_files=files)
    raise ValueError('Could not verify free space on /data')


def run(argv,env=None,timeout=15):
    result=subprocess.run(argv if isinstance(argv,str) else [str(x) for x in argv],capture_output=True,text=True,encoding='utf-8',errors='replace',
                          timeout=timeout,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    text=(result.stdout+'\n'+result.stderr).strip()
    if result.returncode: raise ValueError(f'Exit {result.returncode}: {text[:1600]}')
    return text


def qnx_environment(sdp):
    script=Path(sdp).resolve()/'qnxsdp-env.bat'
    if not script.is_file(): raise ValueError('Missing qnxsdp-env.bat; install/choose the QNX SDP root')
    if any(c in str(script) for c in '"\r\n%'): raise ValueError('Unsupported characters in SDK path')
    # Match common.ps1's process-local SDK initialization. Never report the full environment.
    cmd=Path(os.environ['SystemRoot'])/'System32/cmd.exe'
    # cmd's /s /c quote rules differ from Windows C argv rules. Passing this as
    # a Python argv list would insert literal backslashes before the inner quotes.
    output=run(f'"{cmd}" /d /s /c "call "{script}" >nul && set"')
    env=os.environ.copy()
    found={}
    for line in output.splitlines():
        name,sep,value=line.partition('=')
        if sep and name.upper() in {'QNX_HOST','QNX_TARGET','PATH'}: found[name.upper()]=value
    if not {'QNX_HOST','QNX_TARGET','PATH'}<=found.keys(): raise ValueError('SDK did not initialize compiler paths')
    env.update(found)
    return env


def main():
    home=Path.home()
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdp',type=Path,default=home/'qnx800')
    parser.add_argument('--cmake',type=Path,default=home/'QNXProjects/tools/cmake-4.4.5-windows-x86_64/bin/cmake.exe')
    parser.add_argument('--ninja',type=Path,default=home/'QNXProjects/tools/ninja-1.13.2/ninja.exe')
    parser.add_argument('--node',type=Path,default=Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'nodejs/node.exe')
    parser.add_argument('--with-tests',action='store_true',help='Require Node.js for frontend tests')
    parser.add_argument('--target',help='Optional read-only strict SSH check against this IPv4 address')
    parser.add_argument('--key',type=Path,default=home/'.ssh/faultlab_qnx_ed25519')
    parser.add_argument('--known-hosts',type=Path,default=home/'QNXProjects/targets/vmware-qnx800-x86_64/local/ssh-ident')
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    report={'schema_version':1,'created_utc':datetime.now(timezone.utc).isoformat(),'checks':[],
            'scope':'Setup diagnostics; compiler licensing and native behavior require a build and target run.'}
    def check(name, fn):
        try: detail=fn(); verdict='PASS'
        except (OSError,ValueError,subprocess.SubprocessError) as error: detail=str(error); verdict='FAIL'
        report['checks'].append(dict(name=name,verdict=verdict,detail=detail))
        print(f'{verdict}: {name}: {detail}',flush=True)
        return verdict=='PASS'
    def require(condition,detail):
        if not condition: raise ValueError(detail)
        return detail
    def tool(path,minimum):
        output=run([path,'--version'])
        if version(output)<minimum: raise ValueError('Tool version is below '+'.'.join(map(str,minimum)))
        return output.splitlines()[0]
    check('Windows host',lambda:require(os.name=='nt','Windows host required by these development scripts'))
    check('Python',lambda:require(sys.version_info>=(3,12),'Python '+sys.version.split()[0]+'; requires 3.12 or newer (3.13 tested)'))
    check('Build path compatibility',lambda:build_paths(ROOT,args.sdp))
    check('CMake',lambda:tool(args.cmake,(3,24,0)))
    check('Ninja',lambda:tool(args.ninja,(1,10,0)))
    if args.with_tests: check('Node.js tests',lambda:tool(args.node,(18,0,0)))
    ssh=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32/OpenSSH/ssh.exe'
    check('OpenSSH client',lambda:run([ssh,'-V']).splitlines()[0])
    check('SCP client',lambda:require(ssh.with_name('scp.exe').is_file(),'Windows SCP client present'))
    def sdk():
        env=qnx_environment(args.sdp)
        if not (Path(env['QNX_TARGET'])/'usr/include/sys/neutrino.h').is_file(): raise ValueError('QNX target headers missing')
        return run([Path(env['QNX_HOST'])/'usr/bin/qcc.exe','-Vgcc_ntox86_64','--version'],env=env).splitlines()[0]
    check('QNX x86_64 toolchain',sdk)
    if args.target:
        def target():
            address=str(ipaddress.IPv4Address(args.target))
            if not args.key.is_file() or not args.known_hosts.is_file(): raise ValueError('Provide an existing private key and a verified known-hosts file; credentials are not packaged')
            options=['-o','MACs=hmac-sha2-256-etm@openssh.com','-o','BatchMode=yes','-o','ConnectTimeout=8',
                     '-o','ConnectionAttempts=1','-o','StrictHostKeyChecking=yes','-o','IdentitiesOnly=yes',
                     '-o',f'UserKnownHostsFile={args.known_hosts}','-i',str(args.key)]
            return target_facts(run([ssh,*options,'root@'+address,'uname -s; uname -r; uname -p; id -u; df -k /data; df -g /data'],timeout=15))
        check('QNX target and free space',target)
    report['verdict']='PASS' if all(c['verdict']=='PASS' for c in report['checks']) else 'FAIL'
    output=args.output or ROOT/'artifacts'/('setup-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))/'report.json'
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x',encoding='utf-8') as file: json.dump(report,file,indent=2);file.write('\n')
    print(report['verdict']+': '+str(output))
    return 0 if report['verdict']=='PASS' else 1


if __name__=='__main__': raise SystemExit(main())
