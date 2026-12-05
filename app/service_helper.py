"""Elevated, authenticated loopback service manager for SwitchNest Windows v1.0.7."""
import argparse
import ipaddress
import re
import socket
import os
import subprocess
import sys
import time
from pathlib import Path
from multiprocessing.connection import Client

CREATE_NO_WINDOW=getattr(subprocess,'CREATE_NO_WINDOW',0)
LOG_DIR=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'SwitchNest'/'logs'

class Manager:
    def __init__(self,main_exe):
        self.main_exe=main_exe
        self.hotspot_owned=False
        self.firewall_rules=[]
        self.guard_failed=False
        self.windivert_owned=False
        self.services={}
        self.ready={}
        self.specs={}
        self.recover=False
        self.last_attempt={}
        self.counts={n:0 for n in ('Guard','DNS','HTTP','Bridge')}
        self.recovered={}
        self.events=[]
    def start_one(self,name,script,args):
        previous=self.services.get(name)
        if previous and previous.poll() is None:return
        LOG_DIR.mkdir(parents=True,exist_ok=True)
        log=LOG_DIR/(name.lower()+'.log')
        # Fresh log per service launch: never accept stale READY from an older process.
        log.write_text('', encoding='utf-8')
        if getattr(sys,'frozen',False):
            cmd=[self.main_exe,'--service',name.lower(),'--log-file',str(log),'--',*args]
        else:
            cmd=[sys.executable,'-u',str(Path(__file__).parent/script),*args]
        out=subprocess.DEVNULL if getattr(sys,'frozen',False) else log.open('a',encoding='utf-8')
        proc=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=out,stderr=subprocess.STDOUT if out is not subprocess.DEVNULL else subprocess.DEVNULL,creationflags=CREATE_NO_WINDOW)
        if out is not subprocess.DEVNULL:out.close()
        self.services[name]=proc
        self.ready[name]=False
        self.events.append(f'[helper] {name} started PID {proc.pid}')
    def configure_firewall(self, gateway):
        """Scope inbound traffic to the hotspot address and subnet only.

        Persistent rules are reused across launches, preventing repeated Windows
        Defender Firewall prompts for the service executable. No public/Ethernet
        interfaces are opened. Windows may still prompt if policy blocks changes.
        """
        gateway_ip=ipaddress.IPv4Address(gateway)
        subnet=str(ipaddress.IPv4Network(f'{gateway}/24', strict=False))
        if not gateway_ip.is_private:
            raise RuntimeError('Refusing firewall rules for a non-private gateway')
        # The executable running DNS and HTTP is the main EXE, not this helper.
        # Bind to the exact hotspot local address and remote subnet.
        rules=(('HTTP','TCP',80),('DNS','UDP',5353))
        for label,proto,port in rules:
            name=f'SwitchNest Hotspot {label} {gateway} v1'
            # Delete only our own named rule; never alter Windows ICS rules.
            subprocess.run(['netsh','advfirewall','firewall','delete','rule',f'name={name}'],
                capture_output=True,text=True,timeout=12,creationflags=CREATE_NO_WINDOW)
            cmd=['netsh','advfirewall','firewall','add','rule',f'name={name}',
                 'dir=in','action=allow',f'program={self.main_exe}',
                 f'protocol={proto}',f'localport={port}',f'localip={gateway}',
                 f'remoteip={subnet}','profile=any','enable=yes']
            result=subprocess.run(cmd,capture_output=True,text=True,timeout=15,creationflags=CREATE_NO_WINDOW)
            if result.returncode:
                self.events.append(f'[firewall] {label} rule failed: {result.stderr.strip() or result.stdout.strip()}')
            else:
                self.events.append(f'[firewall] Scoped {label} rule: {gateway}:{port}, remote {subnet}')

    def stop_owned_hotspot(self):
        if not self.hotspot_owned:
            return
        try:
            import hotspot_control
            hotspot_control.stop()
            self.events.append('[hotspot] SwitchNest-owned hotspot stopped during helper cleanup')
            self.hotspot_owned=False
        except Exception as exc:
            self.events.append(f'[hotspot] Cleanup failed: {exc}')

    def start(self,gateway,switch_ip):
        # WinRT may report "On" while Windows ICS is still rebuilding the
        # virtual adapter. Probe the actual bind address in this elevated
        # process; GUI-side IP checks are not sufficient.
        gateway=str(ipaddress.IPv4Address(gateway))
        deadline=time.monotonic()+35
        last_error=None
        while True:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                try:
                    probe.bind((gateway, 0))
                    break
                except OSError as exc:
                    last_error=exc
            if time.monotonic()>=deadline:
                raise RuntimeError(
                    f'Hotspot gateway {gateway} is still unavailable to the elevated helper '
                    f'after 35 seconds. Windows may be reconfiguring ICS. '
                    f'Last bind error: {last_error}')
            time.sleep(1)
        self.events.append(f'[helper] Gateway {gateway} bind check passed')
        self.configure_firewall(gateway)
        self.guard_failed=False
        # Install the egress guard before starting DNS, HTTP or Bridge.
        # A running hotspot without this guard is NOT an offline hotspot.
        ps = ("(Get-NetIPAddress -IPAddress '" + gateway + "' -AddressFamily IPv4 "
              "-ErrorAction Stop | Select-Object -First 1 -ExpandProperty InterfaceIndex)")
        result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',ps],
                              capture_output=True,text=True,timeout=12,creationflags=CREATE_NO_WINDOW)
        try:
            if result.returncode: raise ValueError(result.stderr.strip())
            ifindex=int(result.stdout.strip())
            if ifindex <= 0: raise ValueError('Invalid interface index')
        except (ValueError,TypeError) as exc:
            raise RuntimeError('Offline guard cannot identify the hotspot adapter: '+str(exc)) from exc
        self.specs={'Guard':('offline_guard.py',['--gateway',gateway,'--interface-index',str(ifindex)]),
                    'DNS':('dns_server.py',['--gateway',gateway]),
                    'HTTP':('http_server.py',['--bind',gateway]),
                    'Bridge':('dns_bridge.py',['--gateway',gateway,'--switch-ip',switch_ip,'--interface-index',str(ifindex)])}
        # Do not claim or stop a driver that was already running before us.
        prior = subprocess.run(['sc.exe', 'query', 'WinDivert'], capture_output=True, text=True,
                               timeout=5, creationflags=CREATE_NO_WINDOW)
        self.windivert_owned = prior.returncode != 0 or not re.search(r'STATE\s*:\s*4\s+RUNNING', prior.stdout)
        self.start_one('Guard',*self.specs['Guard'])
        # The guard must actually initialize both handles before other services start.
        self.wait_ready('Guard', '[guard] READY:', 15)
        self.events.append('[offline] Guard filters active; verify isolation with a phone')
        for name in ('DNS', 'HTTP'):
            self.start_one(name,*self.specs[name])
        self.start_one('Bridge',*self.specs['Bridge'])
        self.wait_ready('Bridge', '[bridge] READY:', 15)
        for name in ('DNS', 'HTTP'):
            proc=self.services[name]
            if proc.poll() is not None:
                raise RuntimeError(f'{name} exited during startup; inspect {name.lower()}.log')
            self.ready[name]=True

    def wait_ready(self, name, marker, timeout):
        """Read only this process's fresh log; an old READY cannot pass startup."""
        proc=self.services[name]
        log=LOG_DIR/(name.lower()+'.log')
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            if proc.poll() is not None:
                raise RuntimeError(f'{name} exited during initialization; inspect {log}')
            try:
                content=log.read_text(encoding='utf-8', errors='replace')
                if marker in content:
                    if proc.poll() is not None:
                        raise RuntimeError(f'{name} exited after reporting READY')
                    self.ready[name]=True
                    return
            except FileNotFoundError:
                pass
            time.sleep(0.15)
        raise RuntimeError(f'{name} did not report READY within {timeout}s; inspect {log}')

    @staticmethod
    def _app_local_driver_path(binary_path, app_dir):
        """Match the app's driver even when SCM uses the Windows native path prefix."""
        import ntpath
        raw = binary_path.strip().strip('"')
        for prefix in ('\\??\\', '\\\\?\\'):
            if raw.startswith(prefix):
                raw = raw[len(prefix):]
                break
        raw = ntpath.normcase(ntpath.normpath(raw))
        root = ntpath.normcase(ntpath.normpath(str(app_dir)))
        return ntpath.isabs(raw) and raw.startswith(root.rstrip('\\') + '\\')

    def release_owned_windivert_driver(self):
        """Stop only our WinDivert driver after capture subprocesses have exited."""
        if os.name != 'nt' or not self.windivert_owned:
            return
        try:
            app_dir = Path(self.main_exe).resolve().parent
            config = subprocess.run(
                ['sc.exe', 'qc', 'WinDivert'], capture_output=True, text=True,
                timeout=5, creationflags=CREATE_NO_WINDOW)
            if config.returncode:
                self.events.append('[guard] WinDivert service unavailable; cleanup skipped')
                return
            match = re.search(r'^\s*BINARY_PATH_NAME\s*:\s*(.+)$',
                              config.stdout, re.MULTILINE | re.IGNORECASE)
            if not match or not self._app_local_driver_path(match.group(1), app_dir):
                self.events.append('[guard] WinDivert path is not app-local; not stopping')
                return
            status = subprocess.run(
                ['sc.exe', 'query', 'WinDivert'], capture_output=True, text=True,
                timeout=5, creationflags=CREATE_NO_WINDOW)
            if not re.search(r'STATE\s*:\s*4\s+RUNNING', status.stdout):
                self.windivert_owned = False
                return
            stopped = subprocess.run(
                ['sc.exe', 'stop', 'WinDivert'], capture_output=True, text=True,
                timeout=8, creationflags=CREATE_NO_WINDOW)
            if stopped.returncode:
                self.events.append('[guard] WinDivert stop declined or in use: ' +
                                   (stopped.stderr.strip() or stopped.stdout.strip())[:240])
                return
            for _ in range(15):
                state = subprocess.run(
                    ['sc.exe', 'query', 'WinDivert'], capture_output=True, text=True,
                    timeout=5, creationflags=CREATE_NO_WINDOW)
                if state.returncode or re.search(r'STATE\s*:\s*1\s+STOPPED', state.stdout):
                    self.windivert_owned = False
                    self.events.append('[guard] WinDivert stopped')
                    return
                time.sleep(0.2)
            self.events.append('[guard] WinDivert stop requested but not confirmed')
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            self.events.append(f'[guard] Driver release skipped: {exc}')

    def stop(self):
        self.specs={}
        # Stop other services first, keep the guard active until last.
        for name,proc in sorted(list(self.services.items()),key=lambda item:item[0]=='Guard'):
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=3)
                except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=3)
            self.events.append(f'[helper] {name} stopped')
        self.services={}
        self.ready={}
        self.release_owned_windivert_driver()
    def tick(self):
        guard=self.services.get('Guard')
        if guard and guard.poll() is not None and not self.guard_failed:
            self.guard_failed=True
            self.events.append('[offline] CRITICAL: Guard exited; stopping services and SwitchNest-owned hotspot')
            self.stop()
            self.stop_owned_hotspot()
            return
        if not self.recover:return
        now=time.monotonic()
        for name,(script,args) in list(self.specs.items()):
            proc=self.services.get(name)
            if name == 'Guard': continue  # Never silently restart a failed isolation guard
            if proc and proc.poll() is not None and now-self.last_attempt.get(name,0)>=15:
                self.last_attempt[name]=now
                self.events.append(f'[monitor] {name} exited ({proc.returncode}); restarting')
                self.start_one(name,script,args)
                if name == 'Bridge':
                    try:
                        self.wait_ready('Bridge', '[bridge] READY:', 15)
                    except RuntimeError as exc:
                        self.events.append('[monitor] Bridge restart failed: '+str(exc))
                else:
                    self.ready[name]=self.services[name].poll() is None
                self.counts[name]+=1
                self.recovered[name]=time.strftime('%H:%M:%S')
    def status(self):
        return {name:{'running':bool(self.ready.get(name) and self.services.get(name) and self.services[name].poll() is None),'pid':self.services[name].pid if name in self.services else None,'restarts':self.counts[name],'last_recovery':self.recovered.get(name,'never')} for name in ('Guard','DNS','HTTP','Bridge')}
    def offline(self):
        raise RuntimeError('IPv4 forwarding toggle is not a reliable offline guard; use packet filters and phone verification')

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--port',type=int,required=True)
    p.add_argument('--auth',required=True)
    p.add_argument('--main-exe',required=True)
    a=p.parse_args()
    conn=Client(('127.0.0.1',a.port),authkey=bytes.fromhex(a.auth))
    mgr=Manager(a.main_exe)
    try:
        while True:
            mgr.tick()
            if not conn.poll(1):continue
            request=conn.recv()
            cmd=request.get('command')
            try:
                if cmd=='start':mgr.start(request['gateway'],request['switch_ip']);reply={'ok':True}
                elif cmd=='stop':mgr.stop();reply={'ok':True}
                elif cmd=='status':
                    mgr.recover=bool(request.get('recover',False))
                    mgr.tick()
                    reply={'ok':True,'services':mgr.status(),'events':mgr.events[:100]}
                    mgr.events.clear()
                elif cmd=='hotspot_owned':mgr.hotspot_owned=bool(request.get('owned'));reply={'ok':True}
                elif cmd=='offline':reply={'ok':True,'output':mgr.offline()}
                elif cmd=='quit':mgr.stop();conn.send({'ok':True});break
                else:reply={'ok':False,'error':'Unknown command'}
            except Exception as exc:
                if cmd=='start':
                    mgr.stop()
                    mgr.stop_owned_hotspot()
                reply={'ok':False,'error':str(exc)}
            conn.send(reply)
    except (EOFError,OSError):pass
    finally:
        mgr.stop()
        mgr.stop_owned_hotspot()
        conn.close()
if __name__=='__main__':main()
