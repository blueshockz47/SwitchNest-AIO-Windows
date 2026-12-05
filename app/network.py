"""Conservative network discovery using Windows' own ARP/neighbour cache."""
import ipaddress
import json
import subprocess

def friendly_state(value):
    states={0:'Unreachable',1:'Incomplete',2:'Probe',3:'Delay',4:'Stale',5:'Reachable',6:'Permanent',7:'Unknown'}
    if isinstance(value,int) or str(value).isdigit():
        return states.get(int(value),'Unknown')
    return str(value or 'Unknown')

def neighbours(gateway):
    net=ipaddress.IPv4Network(gateway+'/24', strict=False)
    ps=("Get-NetNeighbor -AddressFamily IPv4 -ErrorAction Stop | "
        "Select-Object IPAddress,LinkLayerAddress,State,InterfaceAlias | ConvertTo-Json -Compress")
    result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',ps],
                          capture_output=True,text=True,timeout=12,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or 'Get-NetNeighbor failed')
    entries=json.loads(result.stdout or '[]')
    if isinstance(entries,dict):entries=[entries]
    found=[]
    for item in entries:
        try: ip=ipaddress.IPv4Address(item['IPAddress'])
        except (ValueError,KeyError,TypeError):continue
        if ip not in net or str(ip)==gateway or friendly_state(item.get('State')) in ('Unreachable','Incomplete'):
            continue
        mac=(item.get('LinkLayerAddress') or '').strip()
        if not mac or mac in ('00-00-00-00-00-00','00:00:00:00:00:00'):continue
        found.append({'ip':str(ip),'mac':mac,'state':friendly_state(item.get('State'))})
    return sorted(found,key=lambda x:int(ipaddress.IPv4Address(x['ip'])))
