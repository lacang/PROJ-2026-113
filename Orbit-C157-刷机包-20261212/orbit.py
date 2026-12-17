"""Orbit local bridge. Python 3.13+ with TLS-PSK. pyserial is needed for USB provisioning only."""
import argparse, getpass, hmac, ipaddress, json, os, queue, re, secrets, socket, socketserver
import ssl, sys, threading, time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
BASE=Path(__file__).resolve().parent
STORE=Path.home()/'.orbit-m5'
PORT=8732
IDENTITY='orbit-c157'
CIPHERS='PSK-AES128-GCM-SHA256:PSK-AES256-GCM-SHA384'
def context(key,server=True):
    if not getattr(ssl,'HAS_PSK',False):
        raise RuntimeError('请用支持 TLS-PSK 的 Python 3.13 或更新版本。')
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version=ctx.maximum_version=ssl.TLSVersion.TLSv1_2
    ctx.set_ciphers(CIPHERS)
    if server:
        ctx.set_psk_server_callback(lambda who:key if who==IDENTITY else b'')
    else:
        # The integration test authenticates via a random PSK, no X.509.
        ctx.check_hostname=False;ctx.verify_mode=ssl.CERT_NONE
        ctx.set_psk_client_callback(lambda hint:(IDENTITY,key))
    return ctx

class Link:
    def __init__(self):
        self.lock=threading.Lock()
        self.session=None
        self.inbox=queue.Queue(64)
        self.outbox=queue.Queue(64)
        self.owner=None
        self.last=0
    def attach(self):
        with self.lock:
            if self.session:return None
            self.inbox=queue.Queue(64);self.outbox=queue.Queue(64)
            self.session=secrets.token_hex(10)
            return self.session,self.inbox,self.outbox
    def detach(self,session):
        with self.lock:
            if self.session==session:self.session=None
    def exchange(self,obj):
        client=obj.get('client')
        lines=obj.get('lines')
        if not isinstance(client,str) or len(client)>40 or not isinstance(lines,list) or len(lines)>20:raise ValueError()
        for line in lines:
            if not isinstance(line,str) or len(line)>439 or not re.fullmatch(r'(?:H1 [0-9]{1,8}|O1 (?:RESET|OFF)|[OS]2 [0-9, ]+|V1 (?:OK|RUN|FAIL|DONE|WAIT|NO)|D1 (?:OK|NO))',line):
                raise ValueError()
        with self.lock:
            now=time.monotonic()
            if self.owner!=client and now-self.last<4:return {'busy':True}
            self.last=now;self.owner=client
            if not self.session:return {'session':None,'lines':[]}
            incoming=[]
            if obj.get('session')==self.session:
                for line in lines:self.outbox.put_nowait(line)
                while not self.inbox.empty():incoming.append(self.inbox.get_nowait())
            return {'session':self.session,'lines':incoming}

class TLSHandler(socketserver.BaseRequestHandler):
    def handle(self):
        active=None
        try:
            self.request.settimeout(4)
            with self.server.ctx.wrap_socket(self.request,server_side=True) as conn:
                active=self.server.link.attach()
                if not active:return
                print('无线设备已通过密钥验证，等待看板。',flush=True)
                _,rx,tx=active
                buf=b'';last=time.monotonic();ping=0
                while time.monotonic()-last<12:
                    if time.monotonic()-ping>3:
                        conn.settimeout(1);conn.sendall(b'H1 1\n');ping=time.monotonic()
                    while not tx.empty():
                        conn.settimeout(1);conn.sendall((tx.get_nowait()+'\n').encode('ascii'))
                    conn.settimeout(.045)
                    try:data=conn.recv(1024)
                    except socket.timeout:continue
                    if not data:break
                    buf+=data
                    while b'\n' in buf:
                        line,buf=buf.split(b'\n',1);line=line.rstrip(b'\r')
                        if len(line)>64:raise ValueError()
                        if line==b'ORBIT C157 2 1':
                            last=time.monotonic()
                        elif re.fullmatch(rb'ORBIT (?:C157 2 [0-9]{1,8}|ACK [0-9]{1,8}|[0-4] [0-7])',line):
                            last=time.monotonic();rx.put_nowait(line.decode('ascii'))
                    if len(buf)>64:break
        except (OSError,ValueError,queue.Full):
            if not active:print('连接未通过验证，请核对两端配对密钥。',flush=True)
        finally:
            if active:self.server.link.detach(active[0]);print('无线设备已断开，等待重连。',flush=True)

class BoardServer(socketserver.ThreadingTCPServer):
    daemon_threads=True
    allow_reuse_address=True
    def __init__(self,ip,key,link,port=PORT):
        self.link=link;self.ctx=context(key)
        super().__init__((ip,port),TLSHandler)

class UI(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def reply(self,code,data=b'',typ='text/plain'):
        self.send_response(code);self.send_header('Content-Type',typ+'; charset=UTF-8')
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('X-Content-Type-Options','nosniff')
        self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        if self.headers.get('Host')!=self.server.host or self.path not in ('/','/Orbit.html'):
            return self.reply(404)
        html=(BASE/'bridge'/'Orbit.html').read_text(encoding='utf-8')
        html=html.replace('/*LOCAL_TOKEN*/null',json.dumps(self.server.token),1)
        self.reply(200,html.encode(),'text/html')
    def do_POST(self):
        if (self.path!='/exchange' or self.headers.get('Host')!=self.server.host or
            self.headers.get('Origin')!='http://'+self.server.host or
            not hmac.compare_digest(self.headers.get('X-Orbit','').encode(),self.server.token.encode())):
            return self.reply(403)
        try:
            n=int(self.headers.get('Content-Length',0))
            if not 0<n<=12288:raise ValueError()
            obj=json.loads(self.rfile.read(n))
            if not isinstance(obj,dict):raise ValueError()
            data=self.server.link.exchange(obj)
        except (ValueError,queue.Full):return self.reply(400)
        self.reply(200,json.dumps(data).encode(),'application/json')
def dashboard(link,port=8765):
    http=ThreadingHTTPServer(('127.0.0.1',port),UI)
    http.host='127.0.0.1:'+str(http.server_address[1])
    http.token=secrets.token_urlsafe(32);http.link=link
    return http

def serial_module():
    try:import serial,serial.tools.list_ports
    except ImportError:raise RuntimeError('请为当前 Python 安装 pyserial，运行 python -m pip install pyserial')
    return serial
def pair(dev,ip=None,key=None,clear=False,probe=False,network=None,password=None):
    serial=serial_module()
    with serial.Serial(dev,115200,timeout=.22,write_timeout=2) as port:
        nonce=str(secrets.randbelow(90000000)+10000000)
        expected=('W1 C157 2 '+nonce+' ').encode()
        deadline=time.monotonic()+7
        while time.monotonic()<deadline:
            port.write(('W1 PROBE '+nonce+'\n').encode())
            line=port.readline(80).strip()
            if line.startswith(expected) and line[len(expected):] in (b'USB',b'LAN'):break
        else:raise RuntimeError('固件没有应答。检查左侧蓝色 Data/PwrIn 接口、数据线、端口和无线版固件。未发送网络参数。')
        print('C157 USB 双向检查通过。')
        if probe:return
        if clear:
            payload=b'W1 CLEAR\n';expected=b'W1 CLEARED'
        else:
            if network is None:network=input('2.4 GHz Wi-Fi 名称（SSID） ')
            if not network:raise ValueError('请填写 Wi-Fi 名称。')
            if password is None:
                if not sys.stdin.isatty():raise RuntimeError('请在本机交互终端中输入无线密码。')
                password=getpass.getpass('无线密码（输入时不显示） ')
            ssid=network.encode();secret=password.encode()
            if not 1<=len(ssid)<=32 or not 8<=len(secret)<=63 or b'\0' in ssid+secret:
                raise ValueError('SSID 须为 1–32 字节，WPA2 密码须为 8–63 字节。')
            payload=f'W1 SET {ssid.hex()} {secret.hex()} {ip} {key.hex()}\n'.encode()
            expected=b'W1 SAVED'
        port.write(payload);port.flush()
        deadline=time.monotonic()+4
        while time.monotonic()<deadline:
            line=port.readline(80).strip()
            if line==expected:
                print('设备已清除无线配置。' if clear else '设备已确认保存配置，等待设备重启。')
                return
            if line==b'W1 ERROR':break
        raise RuntimeError('未收到写入确认。请检查固件版本、串口占用和 NVS 空间。')

def choose_ip(override):
    if override:ip=override
    else:
        found={row[4][0] for row in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET)
               if not row[4][0].startswith('127.')}
        if len(found)==1:ip=found.pop()
        else:ip=input('请输入电脑在家庭局域网内的 IPv4 地址 ').strip()
    addr=ipaddress.IPv4Address(ip)
    if not any(addr in ipaddress.ip_network(n) for n in ('192.168.0.0/16','10.0.0.0/8','172.16.0.0/12')):
        raise ValueError('请使用电脑的家庭局域网 IPv4 地址。')
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as s:s.bind((ip,0))
    return ip
def main():
    a=argparse.ArgumentParser(description='Orbit · CoreP4X 无线桥接')
    g=a.add_mutually_exclusive_group()
    for name in ['pair','check','forget']:g.add_argument('--'+name,metavar='PORT')
    g.add_argument('--list',action='store_true')
    a.add_argument('--host',help='电脑在家庭局域网内的 IPv4 地址')
    args=a.parse_args()
    if args.list:
        ports=list(serial_module().tools.list_ports.comports())
        if not ports:print('未发现串口。')
        for p in ports:print(p.device,p.description)
        return
    if args.forget or args.check:return pair(args.forget or args.check,clear=bool(args.forget),probe=bool(args.check))
    if not getattr(ssl,'HAS_PSK',False):raise RuntimeError('无线模式需要支持 TLS-PSK 的 Python 3.13 或更新版本。')
    STORE.mkdir(mode=0o700,parents=True,exist_ok=True)
    keyfile=STORE/'pair.key';ipfile=STORE/'address'
    if args.pair:
        ip=choose_ip(args.host)
        if not keyfile.exists():
            with os.fdopen(os.open(keyfile,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as f:f.write(secrets.token_bytes(32))
    else:
        if not ipfile.exists():raise RuntimeError('尚未完成首次配网。请先用 --pair 及串口名配对。')
        ip=choose_ip(args.host or ipfile.read_text().strip())
        if ip!=ipfile.read_text().strip():raise RuntimeError('电脑地址已变动，需要重新用 --pair 配置开发板。')
    key=keyfile.read_bytes()
    if len(key)!=32:raise RuntimeError('本机配对密钥长度异常。')
    link=Link()
    with BoardServer(ip,key,link) as server,dashboard(link) as http:
        if args.pair:
            print('接收任务的电脑地址为',ip)
            pair(args.pair,ip,key);ipfile.write_text(ip)
        t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        print('无线桥接地址',ip,PORT,'· 只在本机浏览器打开 http://'+http.host+'/',flush=True)
        try:http.serve_forever()
        finally:server.shutdown()
if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:pass
    except (ValueError,RuntimeError,OSError) as exc:sys.exit('Orbit · '+str(exc))
