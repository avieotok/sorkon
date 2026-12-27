#!/usr/bin/env python3
# עוזר הסריקה של סורקון, ל-Mac. מקבל בקשות רק מהמחשב הזה ורק מהאתר של סורקון,
# ומעביר למדפסת פקודת סריקה בתקן eSCL (AirScan). לא שולח שום דבר לאינטרנט.
import json, os, queue, re, select, ssl, subprocess, sys, threading, time, urllib.error, urllib.parse, urllib.request
import http.client
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = 1
PORT = int(os.environ.get('SORKON_PORT', '47170'))
ORIGINS = set(os.environ.get('SORKON_ORIGINS', 'https://avieotok.github.io').split(','))
DIR = os.path.join(os.path.expanduser('~'), 'Library', 'Application Support', 'Sorkon')
CONF = os.path.join(DIR, 'printer.json')
SCAN = 'http://schemas.hp.com/imaging/escl/2011/05/03'
PWG = 'http://www.pwg.org/schemas/2010/12/sm'
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE  # למדפסות ביתיות יש אישור עצמי


class Problem(Exception):
    def __init__(self, code, text=''):
        super().__init__(text or code)
        self.code = code


def call(method, url, body=None, timeout=20):
    req = urllib.request.Request(url, data=body, method=method, headers={'Content-Type': 'text/xml'} if body else {})
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=CTX))
    try:
        with op.open(req, timeout=timeout) as r:
            return r.status, dict((k.lower(), v) for k, v in r.headers.items()), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict((k.lower(), v) for k, v in e.headers.items()), e.read()
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        r = getattr(e, 'reason', e)
        if getattr(r, 'errno', None) in (1, 13, 65):  # macOS חוסם גישה לרשת המקומית
            raise Problem('blocked', str(r))
        raise Problem('offline', str(r))



def run_lines(args, seconds, stop=None):
    """מריץ dns-sd לזמן קצוב ומחזיר את השורות"""
    out, end = b'', time.time() + seconds
    p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        while time.time() < end:
            if select.select([p.stdout], [], [], 0.2)[0]:
                b = os.read(p.stdout.fileno(), 65536)
                if not b:
                    break
                out += b
                if stop and re.search(stop, out):
                    time.sleep(0.2)
                    if select.select([p.stdout], [], [], 0)[0]:
                        out += os.read(p.stdout.fileno(), 65536)
                    break
    finally:
        p.kill()
        p.wait()
    return out.decode('utf8', 'replace').splitlines()


def discover():
    found = []
    for kind, scheme in (('_uscan._tcp', 'http'), ('_uscans._tcp', 'https')):
        names = []
        for l in run_lines(['/usr/bin/dns-sd', '-B', kind, 'local.'], 3):
            m = re.search(r'\sAdd\s.*?' + re.escape(kind) + r'\.\s+(.+?)\s*$', l)
            if m and m.group(1) not in names:
                names.append(m.group(1))
        for n in names:
            txt = '\n'.join(run_lines(['/usr/bin/dns-sd', '-L', n, kind, 'local.'], 4, rb'can be reached at .*\n.*rs='))
            m = re.search(r'can be reached at (\S+?)\.?:(\d+)', txt)
            if m:
                rs = re.search(r'(?:^|\s)rs=(\S+)', txt)
                path = (rs.group(1) if rs else 'eSCL').strip('/')
                found.append({'name': n, 'base': '%s://%s:%s/%s' % (scheme, m.group(1), m.group(2), path)})
        if found:
            break
    return found


def load():
    try:
        with open(CONF, encoding='utf8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save(c):
    os.makedirs(DIR, exist_ok=True)
    with open(CONF, 'w', encoding='utf8') as f:
        json.dump(c, f, ensure_ascii=False)


def text(el, tag, ns):
    e = el.find('.//{%s}%s' % (ns, tag)) if el is not None else None
    return (e.text or '').strip() if e is not None else ''


def capabilities(base):
    st, _, b = call('GET', base + '/ScannerCapabilities', timeout=8)
    if st != 200:
        raise Problem('noscan', 'HTTP %s' % st)
    try:
        return ET.fromstring(b)
    except ET.ParseError:
        raise Problem('noscan', 'xml')


def printer(fresh=False):
    c = None if fresh else load()
    if c:
        try:
            return c, capabilities(c['base'])
        except Problem as e:
            if e.code == 'blocked':
                raise
    last = None
    for f in discover():
        try:
            cap = capabilities(f['base'])
        except Problem as e:
            last = e
            continue
        f['name'] = text(cap, 'MakeAndModel', PWG) or f['name']
        save(f)
        return f, cap
    if last and last.code == 'blocked':
        raise last
    raise Problem('notfound')


def by_address(host):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]{0,80}', host or ''):
        raise Problem('badhost')
    err = Problem('notfound')
    for base in ('http://%s/eSCL' % host, 'http://%s:8080/eSCL' % host, 'https://%s/eSCL' % host):
        try:
            cap = capabilities(base)
        except Problem as e:
            err = e
            continue
        c = {'name': text(cap, 'MakeAndModel', PWG) or host, 'base': base}
        save(c)
        return c, cap
    raise err


def status(base):
    st, _, b = call('GET', base + '/ScannerStatus', timeout=8)
    try:
        r = ET.fromstring(b) if st == 200 else None
    except ET.ParseError:
        r = None
    return text(r, 'State', PWG), text(r, 'AdfState', SCAN)


def info(c, cap):
    state, adf = status(c['base'])
    return {'name': c['name'], 'state': state, 'adf': cap.find('.//{%s}Adf' % SCAN) is not None, 'loaded': adf == 'ScannerAdfLoaded'}


class Job:
    def __init__(self, color, dpi):
        self.pages, self.stop, self.url = queue.Queue(), False, None
        self.color, self.dpi = color, dpi
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        try:
            self.scan()
            self.pages.put(None)
        except Problem as e:
            self.pages.put(e)
        except Exception as e:  # לא משאירים את הדף מחכה לנצח
            self.pages.put(Problem('failed', repr(e)))

    def scan(self):
        c, cap = printer()
        state, adf = status(c['base'])
        if state == 'Stopped':
            raise Problem('stopped')
        feeder = cap.find('.//{%s}Adf' % SCAN) is not None and adf == 'ScannerAdfLoaded'
        if adf in ('ScannerAdfJam', 'ScannerAdfHatchOpen'):
            raise Problem('jam')
        box = cap.find('.//{%s}%s' % (SCAN, 'AdfSimplexInputCaps' if feeder else 'PlatenInputCaps'))
        num = lambda t, d: min(d, int(text(box, t, SCAN) or d))
        ver = text(cap, 'Version', PWG) or '2.0'
        xml = ('<?xml version="1.0" encoding="UTF-8"?><scan:ScanSettings xmlns:scan="%s" xmlns:pwg="%s"><pwg:Version>%s</pwg:Version>'
               '<scan:Intent>Document</scan:Intent><pwg:ScanRegions><pwg:ScanRegion><pwg:ContentRegionUnits>escl:ThreeHundredthsOfInches</pwg:ContentRegionUnits>'
               '<pwg:Height>%d</pwg:Height><pwg:Width>%d</pwg:Width><pwg:XOffset>0</pwg:XOffset><pwg:YOffset>0</pwg:YOffset></pwg:ScanRegion></pwg:ScanRegions>'
               '<pwg:InputSource>%s</pwg:InputSource><scan:ColorMode>%s</scan:ColorMode><scan:XResolution>%d</scan:XResolution><scan:YResolution>%d</scan:YResolution>'
               '<pwg:DocumentFormat>image/jpeg</pwg:DocumentFormat>%s</scan:ScanSettings>') % (
            SCAN, PWG, re.sub(r'[^0-9.]', '', ver), num('MaxHeight', 3508), num('MaxWidth', 2480), 'Feeder' if feeder else 'Platen',
            'RGB24' if self.color else 'Grayscale8', self.dpi, self.dpi,
            '<scan:DocumentFormatExt>image/jpeg</scan:DocumentFormatExt>' if cap.find('.//{%s}DocumentFormatExt' % SCAN) is not None else '')
        for t in range(12):
            st, h, _ = call('POST', c['base'] + '/ScanJobs', xml.encode())
            if st == 201:
                break
            if st != 503 or self.stop:
                raise Problem('busy' if st in (409, 503) else 'refused', 'HTTP %s' % st)
            time.sleep(1.5)
        else:
            raise Problem('busy')
        loc = urllib.parse.urlsplit(h.get('location', ''))
        if not loc.path:
            raise Problem('refused', 'location')
        b = urllib.parse.urlsplit(c['base'])
        self.url = '%s://%s%s' % (b.scheme, b.netloc, loc.path.rstrip('/'))  # תמיד אל אותה מדפסת
        n, waits = 0, 0
        while not self.stop:
            st, h, data = call('GET', self.url + '/NextDocument', timeout=150)
            if st == 200 and data:
                n, waits = n + 1, 0
                self.pages.put(data)
                if not feeder or n >= 100:
                    break
            elif st == 503 and waits < 60:
                waits += 1
                time.sleep(1)
            elif st in (404, 410) and n:
                break
            else:
                raise Problem('jam' if feeder and status(c['base'])[1] == 'ScannerAdfJam' else 'failed', 'HTTP %s' % st)
        self.end()

    def end(self):
        if self.url:
            try:
                call('DELETE', self.url, timeout=5)
            except Problem:
                pass


JOB = {'id': 0, 'job': None}
LOCK = threading.Lock()


class Web(BaseHTTPRequestHandler):
    server_version = 'Sorkon'
    protocol_version = 'HTTP/1.1'

    def log_message(self, *a):
        pass

    def ok_caller(self):
        host = (self.headers.get('Host') or '').rsplit(':', 1)[0]
        return self.headers.get('Origin') in ORIGINS and host in ('localhost', '127.0.0.1')

    def send(self, code, body=b'', kind='application/json'):
        if isinstance(body, dict):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        if self.headers.get('Origin') in ORIGINS:
            self.send_header('Access-Control-Allow-Origin', self.headers['Origin'])
            self.send_header('Access-Control-Allow-Private-Network', 'true')
            self.send_header('Access-Control-Allow-Local-Network', 'true')
            self.send_header('Access-Control-Allow-Headers', 'content-type')
        self.send_header('Vary', 'Origin')
        self.send_header('Cache-Control', 'no-store')
        if code != 204:
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if code != 204:
            self.wfile.write(body)

    def do_OPTIONS(self):
        self.send(204 if self.ok_caller() else 403)

    def do_GET(self):
        self.handle_api(None)

    def do_POST(self):
        n = min(int(self.headers.get('Content-Length') or 0), 4096)
        raw = self.rfile.read(n)
        try:
            self.handle_api(json.loads(raw or b'{}'))
        except ValueError:
            self.send(400, {'error': 'json'})

    def handle_api(self, d):
        if not self.ok_caller():
            return self.send(403, {'error': 'origin'})
        u = urllib.parse.urlsplit(self.path)
        try:
            if d is None and u.path == '/ping':
                return self.send(200, {'app': 'sorkon', 'v': VERSION})
            if d is not None and u.path == '/scanner':
                c, cap = by_address(d['host']) if d.get('host') else printer(bool(d.get('fresh')))
                return self.send(200, info(c, cap))
            if d is not None and u.path == '/scan':
                with LOCK:
                    if JOB['job']:
                        JOB['job'].stop = True
                    JOB['id'] += 1
                    JOB['job'] = Job(d.get('color', True) is not False, d.get('dpi') if d.get('dpi') in (200, 300, 600) else 300)
                    return self.send(200, {'id': JOB['id']})
            if d is None and u.path == '/next':
                i = urllib.parse.parse_qs(u.query).get('id', [''])[0]
                if i != str(JOB['id']) or not JOB['job']:
                    return self.send(404, {'error': 'job'})
                p = JOB['job'].pages.get(timeout=280)
                if p is None:
                    JOB['job'] = None
                    return self.send(204)
                if isinstance(p, Problem):
                    JOB['job'] = None
                    raise p
                return self.send(200, p, 'image/jpeg')
            if d is not None and u.path == '/cancel':
                j = JOB['job']
                if j:
                    j.stop = True
                    j.end()
                return self.send(200, {'ok': True})
            self.send(404, {'error': 'path'})
        except queue.Empty:
            self.send(504, {'error': 'failed'})
        except Problem as e:
            self.send(502, {'error': e.code, 'detail': str(e)})
        except (BrokenPipeError, ConnectionResetError):
            pass


def main():
    if '--find' in sys.argv:
        try:
            c, _ = printer(True)
            print(c['name'])
            return 0
        except Problem as e:
            print(e.code)
            return 1
    ThreadingHTTPServer(('127.0.0.1', PORT), Web).serve_forever()


if __name__ == '__main__':
    sys.exit(main())
