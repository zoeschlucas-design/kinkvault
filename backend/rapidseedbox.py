"""RapidSeedbox SFTP source adapter. Credentials are encrypted at rest by the application."""
import os
import stat
import hashlib
import time
import posixpath
from contextlib import contextmanager

IMAGE = {"jpg","jpeg","png","webp","gif","bmp","avif"}
VIDEO = {"mp4","mov","mkv","webm","avi","m4v"}
MAX_FILES = 1000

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
        pending = [folder_id or ""]
        files = []
        while pending:
            node = _list(sftp,pending.pop())
            files.extend(node["files"])
            pending.extend(f["id"] for f in node["folders"])
            if len(files)>MAX_FILES:
                raise ValueError("Select fewer than 1001 files per import")
        return files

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
