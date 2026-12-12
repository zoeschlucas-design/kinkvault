"""RapidSeedbox SFTP source adapter. Credentials are encrypted at rest by the application."""
import os
import stat
import hashlib
import time
import posixpath
from contextlib import contextmanager

IMAGE = {"jpg","jpeg","png","webp","gif","bmp","avif"}
VIDEO = {"mp4","mov","mkv","webm","avi","m4v","wmv"}
MAX_FILES = 10000
MAX_FOLDERS = 10000


class ImportSelectionLimit(ValueError):
    """A bounded folder scan or selection exceeded the per-job limit."""


def check_file_limit(count):
    if count > MAX_FILES:
        raise ImportSelectionLimit(
            f"An import can include up to {MAX_FILES:,} photos and videos. "
            "Open a smaller subfolder or select files directly. Nothing was queued."
        )


def _collect_tree(folder_id, list_node):
    pending, files, visited = [folder_id or ""], [], set()
    while pending:
        folder = pending.pop()
        if folder in visited:
            continue
        if len(visited) >= MAX_FOLDERS:
            raise ImportSelectionLimit(
                f"An import can scan up to {MAX_FOLDERS:,} folders. "
                "Open a smaller subfolder and try again. Nothing was queued."
            )
        visited.add(folder)
        node = list_node(folder)
        files.extend(node["files"])
        check_file_limit(len(files))
        pending.extend(f["id"] for f in node["folders"])
    return files

_settings_loader = None

def configure_loader(loader):
    global _settings_loader
    _settings_loader = loader

def settings():
    if _settings_loader:
        saved = _settings_loader()
        if saved:
            return saved
    return None

def enabled():
    if settings():
        return True
    return all(os.environ.get(k) for k in ("RAPIDSEEDBOX_HOST","RAPIDSEEDBOX_USER","RAPIDSEEDBOX_PASSWORD","RAPIDSEEDBOX_KNOWN_HOSTS"))

@contextmanager
def connection(config=None):
    import paramiko
    client = paramiko.SSHClient()
    config = config or settings()
    if config:
        import base64
        host = config["host"]
        port = int(config["port"])
        kind, encoded = config["host_key"].split()[:2]
        key = paramiko.PKey.from_type_string(kind, base64.b64decode(encoded, validate=True))
        client.get_host_keys().add(host if port == 22 else f"[{host}]:{port}", kind, key)
    else:
        client.load_host_keys(os.environ["RAPIDSEEDBOX_KNOWN_HOSTS"])
    client.set_missing_host_key_policy(paramiko.RejectPolicy())
    sock = None
    try:
        if config:
            import socket
            sock = socket.create_connection((public_endpoint(config["host"], config["port"]), int(config["port"])), timeout=15)
        client.connect(config["host"] if config else os.environ["RAPIDSEEDBOX_HOST"], port=int(config["port"] if config else os.environ.get("RAPIDSEEDBOX_PORT","22")), username=config["username"] if config else os.environ["RAPIDSEEDBOX_USER"], password=config["password"] if config else os.environ["RAPIDSEEDBOX_PASSWORD"], sock=sock, look_for_keys=False, allow_agent=False, timeout=15, banner_timeout=15, auth_timeout=15)
        with client.open_sftp() as sftp:
            sftp.get_channel().settimeout(60)
            yield sftp
    finally:
        client.close()
        if sock:
            sock.close()

def resolve(sftp, relative):
    root = sftp.normalize((settings() or {}).get("root",os.environ.get("RAPIDSEEDBOX_ROOT",".")))
    relative = relative or ""
    if relative.startswith("/") or ".." in relative.split("/") or "\x00" in relative:
        raise ValueError("Invalid remote path")
    target = sftp.normalize(posixpath.join(root,relative))
    if target != root and not target.startswith(root.rstrip("/")+"/"):
        raise ValueError("Remote path outside import root")
    return target

def media_type(name):
    ext = name.rsplit(".",1)[-1].lower()
    return "image" if ext in IMAGE else "video" if ext in VIDEO else None

def _list(sftp, folder):
    folders, files = [], []
    for entry in sftp.listdir_attr(resolve(sftp,folder)):
        if entry.filename in (".","..") or "/" in entry.filename:
            continue
        path = posixpath.join(folder or "",entry.filename)
        if stat.S_ISDIR(entry.st_mode):
            folders.append({"id":path,"name":entry.filename})
        elif stat.S_ISREG(entry.st_mode) and media_type(entry.filename):
            files.append({"file_id":path,"name":entry.filename,"media_type":media_type(entry.filename),"size":entry.st_size})
    return {"folders":folders,"files":files}

def list_folder(folder_id=None):
    with connection() as sftp:
        return _list(sftp,folder_id)

def collect_folder_media(folder_id):
    with connection() as sftp:
        return _collect_tree(folder_id, lambda folder: _list(sftp, folder))


def _download_once(item,tmpdir,progress=None):
    path = item["file_id"]
    name = posixpath.basename(path)
    kind = media_type(name)
    if not kind:
        raise ValueError("Unsupported media")
    ext = name.rsplit(".",1)[-1].lower()
    local = os.path.join(tmpdir,"payload."+ext)
    with connection() as sftp:
        remote = resolve(sftp,path)
        before = sftp.stat(remote)
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("Not a regular file")
        limit = int(os.environ.get("RAPIDSEEDBOX_MAX_BYTES",str(5*1024**3)))
        if before.st_size > limit:
            raise ValueError("File exceeds configured import limit")
        def callback(done,total):
            if done > limit:
                raise ValueError("File exceeds configured import limit")
            if progress:
                progress(done,total)
        sftp.get(remote,local,callback=callback,prefetch=False)
        after = sftp.stat(remote)
        if os.path.getsize(local)!=before.st_size or after.st_size!=before.st_size or after.st_mtime!=before.st_mtime:
            raise ValueError("Remote file changed during transfer")
    return {"path":local,"ext":ext,"media_type":kind,"title":name}

def download_file(item,tmpdir,progress=None):
    import paramiko
    for attempt in range(3):
        try:
            result = _download_once(item,tmpdir,progress)
            digest = hashlib.sha256()
            with open(result["path"],"rb") as source:
                for chunk in iter(lambda: source.read(1024*1024), b""):
                    digest.update(chunk)
            result["file_hash"] = digest.hexdigest()
            return result
        except (OSError, EOFError, paramiko.SSHException) as exc:
            if isinstance(exc, (paramiko.AuthenticationException, paramiko.BadHostKeyException)) or attempt == 2:
                raise
            time.sleep(2**attempt)

def public_endpoint(host, port):
    import socket, ipaddress
    port = int(port)
    if not 1 <= port <= 65535:
        raise ValueError("Invalid port")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if not host.lower().endswith(".rapidseedbox.com"):
            raise ValueError("Use a public IP or RapidSeedbox hostname")
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(x[4][0]).is_global for x in addresses):
        raise ValueError("Non-public address rejected")
    return addresses[0][4][0]

def discover_host_key(host, port):
    import socket, paramiko, base64
    ip = public_endpoint(host, port)
    with socket.create_connection((ip, int(port)), timeout=10) as sock:
        transport = paramiko.Transport(sock)
        try:
            transport.start_client(timeout=10)
            key = transport.get_remote_server_key()
            return {"host_key":key.get_name()+" "+key.get_base64(),
                    "fingerprint":"SHA256:"+base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")}
        finally:
            transport.close()

def test_connection(config):
    public_endpoint(config["host"], config["port"])
    with connection(config) as sftp:
        root = sftp.normalize(config["root"])
        if not stat.S_ISDIR(sftp.stat(root).st_mode):
            raise ValueError("Not a directory")
        sftp.listdir_attr(root)

# HTTPS directory transport (HTTP Basic authentication).
def _https_request(config, relative="", stream=False):
    import requests
    from urllib.parse import urlsplit, quote
    base=urlsplit(config["host"])
    if base.scheme!="https" or not base.hostname or not base.hostname.endswith(".seedbox.vip") or base.username or base.password or base.query or base.fragment or base.port not in (None,443):
        raise ValueError("Use a valid seedbox.vip HTTPS downloads URL")
    import socket, ipaddress
    if any(not ipaddress.ip_address(a[4][0]).is_global for a in socket.getaddrinfo(base.hostname,443,type=socket.SOCK_STREAM)):
        raise ValueError("Non-public endpoint")
    if relative.startswith("/") or any(x in (".","..") for x in relative.split("/") if x) or "\x00" in relative:
        raise ValueError("Invalid relative path")
    url=config["host"].rstrip("/")+"/"+quote(relative,safe="/")
    response=requests.get(url,auth=(config["username"],config["password"]),stream=stream,timeout=(15,60),allow_redirects=False)
    if response.status_code!=200:
        response.close()
        raise ValueError("HTTPS downloads returned HTTP "+str(response.status_code))
    return response

def _https_list(config, folder=""):
    from html.parser import HTMLParser
    from urllib.parse import urlsplit, unquote
    class Links(HTMLParser):
        def __init__(self):
            super().__init__()
            self.links=[]
        def handle_starttag(self,tag,attrs):
            if tag=="a":
                self.links.append(dict(attrs).get("href",""))
    with _https_request(config,(folder.rstrip("/")+"/") if folder else "",True) as response:
        data=b""
        for chunk in response.iter_content(65536):
            data+=chunk
            if len(data)>4*1024*1024:
                raise ValueError("Directory listing too large")
    parser=Links()
    parser.feed(data.decode("utf-8",errors="replace"))
    folders,files,seen=[],[],set()
    for href in parser.links:
        try:
            u = urlsplit(href or "")
        except ValueError:
            continue
        # Accept direct child links in relative, root-relative or absolute form.
        # Never follow a different origin or a link outside the current folder.
        if u.query or u.fragment:
            continue
        from urllib.parse import urljoin, quote
        current = config["host"].rstrip("/") + "/" + (quote(folder, safe="/").rstrip("/") + "/" if folder else "")
        parent = urlsplit(current)
        try:
            target = urlsplit(urljoin(current, href))
            if (target.scheme, target.hostname, target.port or 443) != (parent.scheme, parent.hostname, parent.port or 443) or target.username or target.password:
                continue
        except ValueError:
            continue
        prefix = unquote(parent.path)
        decoded = unquote(target.path)
        if not decoded.startswith(prefix):
            continue
        name=decoded[len(prefix):].rstrip("/")
        if not name or name in (".","..") or "/" in name or "\\" in name or "\x00" in name or name in seen:
            continue
        seen.add(name)
        path=posixpath.join(folder,name)
        if u.path.endswith("/"):
            folders.append({"id":path,"name":name})
        elif media_type(name):
            files.append({"file_id":path,"name":name,"media_type":media_type(name),"size":None})
    return {"folders":folders,"files":files}

_sftp_list_folder=list_folder
_sftp_collect=collect_folder_media
_sftp_download=download_file
_sftp_test=test_connection

def list_folder(folder_id=None):
    config=settings()
    if config and config.get("protocol")=="https":
        return _https_list(config,folder_id or "")
    return _sftp_list_folder(folder_id)

def collect_folder_media(folder_id):
    config=settings()
    if not config or config.get("protocol")!="https":
        return _sftp_collect(folder_id)
    return _collect_tree(folder_id, lambda folder: _https_list(config, folder))


def download_file(item,tmpdir,progress=None):
    config=settings()
    if not config or config.get("protocol")!="https":
        return _sftp_download(item,tmpdir,progress)
    relative=item["file_id"]
    name=posixpath.basename(relative)
    kind=media_type(name)
    if not kind: raise ValueError("Unsupported media")
    ext=name.rsplit(".",1)[-1].lower()
    local=os.path.join(tmpdir,"payload."+ext)
    limit=int(os.environ.get("RAPIDSEEDBOX_MAX_BYTES",str(5*1024**3)))
    digest=hashlib.sha256()
    done=0
    with _https_request(config,relative,True) as response:
        if "text/html" in response.headers.get("Content-Type","").lower(): raise ValueError("Unexpected HTML response")
        total=int(response.headers.get("Content-Length","0"))
        if total>limit: raise ValueError("File too large")
        with open(local,"wb") as output:
            for chunk in response.iter_content(1024*1024):
                done+=len(chunk)
                if done>limit: raise ValueError("File too large")
                output.write(chunk)
                digest.update(chunk)
                if progress: progress(done,total)
        if total and done!=total: raise ValueError("Incomplete download")
    return {"path":local,"ext":ext,"media_type":kind,"title":name,"file_hash":digest.hexdigest()}

def test_connection(config):
    if config.get("protocol")=="https":
        node=_https_list(config)
        if not node["folders"] and not node["files"]:
            raise ValueError("No recognizable directory links; verify downloads URL")
        return
    return _sftp_test(config)
