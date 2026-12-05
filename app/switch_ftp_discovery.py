"""Opt-in, bounded local FTP endpoint discovery for SwitchNest."""
import concurrent.futures
import ipaddress
import socket
from network import neighbours

def candidate_hosts(current_host='', limit=254, gateway='192.168.137.1', observed=None):
    candidates=[]
    def add(value):
        try:
            address=ipaddress.ip_address(value)
            if address.version==4 and address.is_private and not address.is_loopback:
                item=str(address)
                if item not in candidates:candidates.append(item)
        except ValueError:
            pass
    for item in observed or []:
        add(item.get('ip','') if isinstance(item,dict) else item)
    add(current_host)
    try:
        ip=ipaddress.ip_address(current_host)
        if ip.version==4 and ip.is_private:
            prefix=str(ip).rsplit('.',1)[0]
            for i in range(2,32):add(f'{prefix}.{i}')
    except ValueError:
        pass
    try:
        gateway_ip=ipaddress.IPv4Address(gateway)
        if gateway_ip.is_private:
            net=ipaddress.IPv4Network(str(gateway_ip)+'/24',strict=False)
            for ip in net.hosts():add(str(ip))
    except ValueError:pass
    return candidates[:limit]

def discover_ftp(current_host='', port=1337, timeout=0.45, max_workers=32, gateway='192.168.137.1'):
    port=int(port)
    if not 1<=port<=65535:raise ValueError('Invalid FTP port')
    try:observed=neighbours(gateway)
    except (OSError,ValueError,RuntimeError):observed=[]
    hosts=candidate_hosts(current_host,gateway=gateway,observed=observed)
    def probe(host):
        try:
            with socket.create_connection((host,port),timeout=timeout) as sock:
                sock.settimeout(timeout)
                banner=sock.recv(96)
                return host if banner.startswith(b'220') else None
        except (OSError,TimeoutError):
            return None
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        return [host for host in pool.map(probe,hosts) if host]
