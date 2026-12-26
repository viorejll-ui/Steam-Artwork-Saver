"""Steam Artwork Saver. No root privileges, no telemetry."""
import asyncio
import datetime
import json
import os
import re
import tempfile
import subprocess
import shutil
import ssl
import pwd
import unicodedata
import time
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode, urljoin
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler, HTTPSHandler, Request

# Decky loads main.py dynamically; make the sibling reader importable.
_plugin_dir = str(Path(__file__).parent)
if _plugin_dir not in sys.path:
    sys.path.insert(0, _plugin_dir)
from deck_buttons import DeckReader
from screen_capture import capture as capture_composed_screen, check_write, session_user

_reader = None
_screen_busy = False
_screen_job = 0
_screen_result = None
_screen_finished = 0.0

async def _capture_screen():
    global _screen_busy, _screen_job, _screen_result, _screen_finished
    if _screen_busy:
        return {"ok":False,"error":"Скриншот уже выполняется","seq":0}
    _screen_busy=True
    _screen_job+=1
    seq=_screen_job
    try:
        folder=screen_destination()
        result=await asyncio.to_thread(capture_composed_screen,folder)
    except Exception as e:
        result={"ok":False,"error":str(e)}
    finally:
        _screen_busy=False
    _screen_result={**result,"seq":seq}
    _screen_finished=time.monotonic()
    return _screen_result

def _status():
    status=_hotkey_reader().status()
    status.update({"screen_busy":_screen_busy,"screen_result":_screen_result,
                   "screen_result_age_ms":int((time.monotonic()-_screen_finished)*1000) if _screen_finished else None})
    return status

async def _emit_chord(seq, choice):
    # The screenshot itself happens in the backend, even if the Steam
    # frontend is temporarily inactive. Only the result is sent to the UI.
    if choice=="screen":
        result=await _capture_screen()
        if result.get("seq"):
            import decky
            await decky.emit("artwork_screen_result",result)
        return
    import decky
    await decky.emit("artwork_hotkey", seq, choice)

def _hotkey_reader():
    global _reader
    if _reader is None:
        _reader = DeckReader(_emit_chord)
    return _reader

LIMIT = 50 * 1024 * 1024
RESIZE_KEYS = {"imw", "imh", "ima", "impolicy", "imcolor", "letterbox", "output-format", "quality", "width", "height"}
HOST = re.compile(r"(?:[a-z0-9-]+\.)*steamusercontent\.com|steamuserimages-[a-z0-9-]+\.akamaihd\.net", re.I)
UGC = re.compile(r"/ugc/\d+/[a-f0-9]{20,128}/?", re.I)


def check_url(raw):
    if not isinstance(raw, str) or len(raw) > 4000:
        raise ValueError("Неверная ссылка")
    u = urlsplit(raw.strip())
    if u.scheme not in ("https", "http") or not u.hostname or not HOST.fullmatch(u.hostname) or u.username or u.password or u.port is not None or not UGC.fullmatch(u.path):
        raise ValueError("Нужна прямая ссылка Steam на изображение /ugc/…")
    return urlunsplit(("https", u.hostname, u.path, u.query, ""))


def original_url(raw):
    u = urlsplit(check_url(raw))
    q = parse_qsl(u.query, keep_blank_values=True)
    if not any(k.lower() in RESIZE_KEYS for k, _ in q):
        return u.geturl()
    return urlunsplit((u.scheme, u.netloc, u.path, urlencode([(k,v) for k,v in q if k.lower() not in RESIZE_KEYS]), ""))


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, check_url(newurl))


def sniff(b):
    if b.startswith(b"\x89PNG\r\n\x1a\n"): return ".png"
    if b.startswith(b"\xff\xd8\xff"): return ".jpg"
    if b.startswith((b"GIF87a", b"GIF89a")): return ".gif"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP": return ".webp"
    if b[4:8] == b"ftyp" and b[8:12] in (b"avif", b"avis"): return ".avif"
    if b.startswith(b"BM"): return ".bmp"
    raise ValueError("Сервер не вернул поддерживаемое изображение")


def destination():
    # Steam Deck's deck user's Pictures folder, never /root/Pictures.
    try:
        home = Path(pwd.getpwnam("deck").pw_dir)
    except KeyError:
        home = Path(os.environ.get("DECKY_USER_HOME") or Path.home())
    if not home.is_absolute() or home == Path("/root"):
        raise ValueError("Домашняя папка пользователя deck не определена")
    return home / "Pictures" / "Steam Artwork"


def screen_destination():
    return destination().parent / "Steam Screenshots"


def prepare_folder(directory):
    # A real temporary write, not just an existence or permission check.
    return check_write(directory,session_user())


def safe_title(title, url):
    if not isinstance(title, str):
        title = ""
    title = unicodedata.normalize("NFC", title)
    title = "".join(c if not (unicodedata.category(c).startswith("C") or c in '/\\:*?"<>|') else "_" for c in title)
    title = re.sub(r"\s+", " ", title).strip(" ._")
    title = re.sub(r"\.(?:jpg|jpeg|png|gif|webp|bmp|avif)$", "", title, flags=re.I)
    title = title.encode("utf-8")[:150].decode("utf-8", errors="ignore").strip(" ._")
    if title.lower() in ("", "image", "artwork", "screenshot", "steam", "изображение", "иллюстрация"):
        parts = urlsplit(url).path.strip("/").split("/")
        return "Steam_" + parts[1] + "_" + parts[2][:12]
    return title


def same_asset(first, second):
    return urlsplit(first).path.rstrip("/").lower() == urlsplit(second).path.rstrip("/").lower()


def curl_fetch(url, path):
    curl = "/usr/bin/curl" if Path("/usr/bin/curl").is_file() else shutil.which("curl")
    if not curl:
        raise RuntimeError("curl не найден")
    start = check_url(url)
    current = start
    deadline = time.monotonic() + 38
    for _ in range(5):
        remaining = max(1, int(deadline - time.monotonic()))
        if remaining <= 1:
            raise TimeoutError("Время загрузки истекло")
        args = [curl, "-q", "--silent", "--show-error", "--noproxy", "*",
                "--proto", "=https", "--connect-timeout", "8",
                "--max-time", str(remaining), "--max-filesize", str(LIMIT),
                "--user-agent", "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
                "--referer", "https://steamcommunity.com/",
                "--header", "Accept: image/avif,image/webp,image/png,image/jpeg,image/gif,*/*;q=0.8",
                "--output", str(path), "--write-out", "%{http_code}\n%{redirect_url}",
                "--", current]
        proc = subprocess.run(args, capture_output=True, text=True, timeout=remaining + 2, check=False)
        status, _, redirect = proc.stdout.partition("\n")
        if proc.returncode:
            raise RuntimeError("curl: " + (proc.stderr.strip()[:300] or str(proc.returncode)))
        if status in ("301", "302", "303", "307", "308") and redirect.strip():
            current = check_url(urljoin(current, redirect.strip()))
            if not same_asset(start, current) or current != original_url(current):
                raise ValueError("Steam перенаправил на другой файл или уменьшенную версию")
            continue
        if status != "200":
            raise RuntimeError("Steam CDN: HTTP " + status)
        if path.stat().st_size <= 0 or path.stat().st_size > LIMIT:
            raise ValueError("Пустой файл или размер больше 50 МБ")
        return
    raise RuntimeError("Слишком много перенаправлений Steam")


def python_fetch(url, path):
    # System certificate bundle also works in Decky's embedded Python.
    cert = next((p for p in ("/etc/ssl/certs/ca-certificates.crt", "/etc/ssl/cert.pem",
                             "/etc/ca-certificates/extracted/tls-ca-bundle.pem") if Path(p).is_file()), None)
    context = ssl.create_default_context(cafile=cert)
    opener = build_opener(ProxyHandler({}), SafeRedirect(), HTTPSHandler(context=context))
    req = Request(check_url(url), headers={"User-Agent": "Mozilla/5.0", "Referer": "https://steamcommunity.com/", "Accept": "image/*"})
    with opener.open(req, timeout=15) as response:
        if not same_asset(url, check_url(response.geturl())) or check_url(response.geturl()) != original_url(response.geturl()):
            raise ValueError("Steam перенаправил на другой файл или уменьшенную версию")
        declared = response.headers.get("Content-Length")
        if declared and int(declared) > LIMIT:
            raise ValueError("Файл больше 50 МБ")
        size = 0
        with path.open("wb") as file:
            while True:
                data = response.read(65536)
                if not data:
                    break
                size += len(data)
                if size > LIMIT:
                    raise ValueError("Файл больше 50 МБ")
                file.write(data)
        if declared and size != int(declared):
            raise ValueError("Изображение загрузилось не полностью")


def fetch_and_save(raw, directory, title=""):
    raw = original_url(raw)
    prepare_folder(directory)
    fd, name = tempfile.mkstemp(prefix=".artwork-", dir=directory)
    os.close(fd)
    tmp = Path(name)
    try:
        try:
            curl_fetch(raw, tmp)
        except Exception as first_error:
            try:
                python_fetch(raw, tmp)
            except Exception as second_error:
                raise RuntimeError(f"Загрузка оригинала не удалась: {first_error}; Python: {second_error}") from second_error
        with tmp.open("rb") as file:
            ext = sniff(file.read(64))
        size = tmp.stat().st_size
        if size <= 64 or size > LIMIT:
            raise ValueError("Некорректный размер изображения")
        base = safe_title(title, raw)
        for n in range(1000):
            target = directory / (base + (f"_{n}" if n else "") + ext)
            try:
                slot = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
                os.close(slot)
            except FileExistsError:
                continue
            try:
                os.chmod(tmp, 0o644)
                # Atomic rename (unlike hard links, works on more filesystems).
                os.replace(tmp, target)
            except Exception:
                target.unlink(missing_ok=True)
                raise
            if target.stat().st_size != size:
                raise OSError("Проверка записанного файла не пройдена")
            return str(target), size
        raise ValueError("Не удалось выбрать свободное имя файла")
    finally:
        tmp.unlink(missing_ok=True)


def save(raw, preview, directory, title=""):
    first = original_url(raw)
    second = original_url(preview)
    if not same_asset(first, second):
        raise ValueError("Ссылки на разные изображения")
    # No thumbnail fallback: try the original only, never URL resize parameters.
    return_path, size = fetch_and_save(first, directory, title)
    return {"ok": True, "path": return_path, "size": size, "original": True}


def one_folder_status(folder):
    try:
        prepare_folder(folder)
        images = [p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in (".png",".jpg",".jpeg",".gif",".webp",".bmp",".avif")]
        latest = max(images, key=lambda p:p.stat().st_mtime).name if images else ""
        return {"ok": True, "path": str(folder), "count": len(images), "latest": latest}
    except Exception as e:
        return {"ok":False,"path":str(folder),"error":str(e)}


def folder_status():
    # Always check each destination independently, even if one fails.
    artwork=one_folder_status(destination())
    screenshots=one_folder_status(screen_destination())
    return {**artwork,"ok":artwork["ok"] and screenshots["ok"],
            "artwork":artwork,"screenshots":screenshots}


def media_page(raw):
    """Classify only Steam Community image gallery and shared-file URLs."""
    try:
        try:
            check_url(raw)
            return "direct"
        except (ValueError,TypeError):
            pass
        u=urlsplit(raw)
        if u.scheme not in ("http","https") or u.hostname not in ("steamcommunity.com","www.steamcommunity.com") or u.username or u.password or u.port:
            return None
        path=u.path.lower().rstrip("/")
        query=dict(parse_qsl(u.query))
        if path=="/sharedfiles/filedetails" and re.fullmatch(r"[0-9]+",query.get("id","")):
            return "details"
        root=r"/(?:app/[0-9]+|id/[^/]+|profiles/[0-9]+)"
        if re.fullmatch(root+r"/(?:images|artwork|screenshots)",path):
            return "gallery"
        if re.fullmatch(root,path) and query.get("section") in ("images","artwork","screenshots"):
            return "gallery"
    except (TypeError, ValueError):
        pass
    return None

def external_viewer(raw):
    """The actual Valve-local ExternalWeb viewer, not arbitrary Steam routes."""
    try:
        u=urlsplit(raw)
        return u.scheme=="https" and u.hostname=="steamloopback.host" and not u.username and not u.password and not u.port and re.fullmatch(r"/routes/externalweb/?",u.path) is not None
    except (ValueError,TypeError):
        return False

def media_page_key(raw):
    u=urlsplit(raw)
    query=dict(parse_qsl(u.query))
    return (u.hostname.removeprefix("www."),u.path.lower().rstrip("/"),query.get("id",""),query.get("appid",""),query.get("section",""))

def media_detail_title(title):
    # Shared file URLs also host guides and workshop items: require the actual
    # Steam page category, not words in the user-authored title.
    parts=str(title).split("::")
    if len(parts)<3:
        return False
    return parts[1].strip().casefold() in {
        "screenshot","artwork","скриншот","иллюстрация","снимок экрана",
        "capture d’écran","capture d'écran","illustration","capture d’écran",
        "captura de pantalla","ilustración","obra de arte","immagine","opera",
        "screenshot","disegno","arte","captura de tela","bildschirmfoto","kunstwerk",
        "屏幕截图","艺术作品","螢幕擷取畫面","藝術作品","スクリーンショット","アートワーク",
        "스크린샷","아트워크"
    }

async def scan_community_views(expected_page=None, external_fallback=False):
    # Optional fallback for Steam's separate browser tabs. Uses existing loopback
    # debugger that Decky itself uses; never enables or exposes a debugger.
    try:
        import aiohttp
    except ImportError:
        return {"items": [], "error": "Отдельный браузер Steam недоступен."}
    exact=expected_page is not None
    external=external_fallback is True and not exact
    scoped=exact or external
    if exact and not media_page(expected_page):
        return {"items": [], "error": "Не раздел изображений Steam."}
    expr = Path(__file__).with_name("scanner.js").read_text(encoding="utf-8")
    if scoped:
        # Capture the evaluated page itself, in case the user navigates after
        # the DevTools target list is read. No cookies or page contents.
        expr="(()=>{const result=("+expr+");return {...result,pageURL:location.href,pageTitle:document.title,pageVisibility:document.visibilityState};})()"

    timeout = aiohttp.ClientTimeout(total=4)
    results = []
    diagnostics=[]
    def eligible(t):
        if not isinstance(t, dict):
            return False
        u=urlsplit(t.get("url",""))
        if scoped:
            url=t.get("url","")
            if external:
                return bool(media_page(url) or external_viewer(url))
            return bool(media_page(url)) and media_page_key(url)==media_page_key(expected_page)
        if u.scheme not in ("http","https"):
            return False
        if u.hostname in ("steamcommunity.com","www.steamcommunity.com"):
            return True
        # Same Valve-local GamepadUI origin used by Decky's own injector.
        return u.scheme=="https" and u.hostname=="steamloopback.host" and (u.path.startswith("/routes/") or u.path=="/index.html")
    try:
        async with aiohttp.ClientSession(timeout=timeout, trust_env=False) as session:
            async with session.get("http://127.0.0.1:8080/json", allow_redirects=False) as resp:
                targets = await resp.json(content_type=None)
            async def scan_target(t):
                try:
                    u = urlsplit(t.get("url", ""))
                    ws = urlsplit(t.get("webSocketDebuggerUrl", ""))
                    if not eligible(t):
                        return []
                    if ws.scheme != "ws" or ws.hostname not in ("localhost", "127.0.0.1", "::1") or ws.port != 8080 or not ws.path.startswith("/devtools/page/"):
                        return []
                    address = "ws://127.0.0.1:8080" + ws.path
                    async with session.ws_connect(address, max_msg_size=1024*1024) as connection:
                        await connection.send_json({"id": 1, "method": "Runtime.evaluate", "params": {"expression": expr, "returnByValue": True}})
                        for _ in range(25):
                            message = await connection.receive(timeout=3)
                            if message.type != aiohttp.WSMsgType.TEXT:
                                break
                            result = json.loads(message.data)
                            if result.get("id") != 1:
                                continue
                            value = result.get("result", {}).get("result", {}).get("value", {})
                            if not isinstance(value, dict):
                                return []
                            if scoped:
                                page_url=value.get("pageURL","")
                                category=media_page(page_url)
                                if external and external_viewer(page_url):
                                    category="viewer"
                                if not category or media_page_key(page_url)!=media_page_key(t.get("url","")) or (exact and media_page_key(page_url)!=media_page_key(expected_page)):
                                    diagnostics.append("страница изменилась")
                                    return []
                                if category=="details" and not media_detail_title(value.get("pageTitle","")):
                                    diagnostics.append("неподходящий тип публикации")
                                    return []
                                if external and category!="viewer" and value.get("pageVisibility")!="visible":
                                    diagnostics.append("скрытая вкладка")
                                    return []
                                items=value.get("items", [])
                                # A direct-image tab must yield its own image, not
                                # an unrelated resource or link from the document.
                                if category=="direct":
                                    items=[item for item in items if isinstance(item,dict) and same_asset(item.get("url",""),page_url)]
                                    if not items:
                                        # A standalone, currently open Steam CDN
                                        # document is itself the desired image.
                                        items=[{"url":page_url,"preview":page_url,"width":0,"height":0,"score":1,"fraction":1}]
                                diagnostics.append("просмотрщик Steam" if category=="viewer" else "галерея" if category=="gallery" else "изображение")
                                return items
                            return value.get("items", [])
                except Exception:
                    return []
                return []
            matches = [t for t in targets if eligible(t)][:12]
            groups = await asyncio.gather(*(scan_target(t) for t in matches))
            if external:
                nonempty=[g for g in groups if g]
                if len(nonempty)>1:
                    asset_sets=[{urlsplit(item.get("url","")).path.rstrip("/").lower() for item in group if isinstance(item,dict) and isinstance(item.get("url"),str)} for group in nonempty]
                    if any(len(assets)!=1 for assets in asset_sets) or len(set.union(*asset_sets))!=1:
                        return {"items":[],"diagnostic":"вкладок с разными изображениями: несколько","error":"Неоднозначная вкладка Steam."}
            for group in groups:
                for item in group:
                    try:
                        item["url"] = check_url(item["url"])
                        item["preview"] = check_url(item["preview"])
                        previous=next((x for x in results if same_asset(x["url"],item["url"])),None)
                        if previous is None:
                            results.append(item)
                        elif not previous.get("title") and item.get("title"):
                            previous["title"]=item["title"]
                    except (ValueError, KeyError, TypeError):
                        continue
            results.sort(key=lambda i: i.get("score", 0), reverse=True)
    except Exception:
        return {"items": [], "error": "Не удалось проверить отдельные вкладки Steam."}
    reply={"items": results[:12]}
    if scoped:
        reply["diagnostic"]="вкладок: "+str(len(matches))+(" · "+", ".join(diagnostics[:6]) if diagnostics else "")
        if not matches and external:
            labels=[]
            for target in targets[:20]:
                try:
                    u=urlsplit(target.get("url",""))
                    if u.hostname in ("steamcommunity.com","www.steamcommunity.com","steamloopback.host"):
                        label=re.sub(r"/(id|profiles)/[^/]+",r"/\1/…",u.path)[:70]
                        label=u.hostname+label
                        if label not in labels:labels.append(label)
                    elif media_page(target.get("url",""))=="direct":
                        if "Steam CDN /ugc" not in labels:labels.append("Steam CDN /ugc")
                except Exception:
                    continue
            if labels:reply["diagnostic"]+=" · "+", ".join(labels[:4])
    return reply


class Plugin:
    async def _main(self):
        try:
            await asyncio.to_thread(folder_status)
        except Exception:
            pass

    async def _unload(self):
        if _reader is not None:
            await _reader.stop()

    async def configure_hotkey(self, choice, screen_choice="off"):
        try:
            await _hotkey_reader().configure(choice,screen_choice)
            return _status()
        except Exception as exc:
            return {"choice": choice, "active": False, "nodes": 0, "reports":0, "seq":0, "error":str(exc)}

    async def hotkey_status(self):
        return _status()

    async def capture_screen(self):
        # Manual capture begins immediately; the open panel is part of the screen.
        return await _capture_screen()

    async def scan_community(self, expected_page=None, external_fallback=False):
        return await scan_community_views(expected_page, external_fallback)

    async def scan_hotkey(self, expected_page=None):
        # Legacy shortcut API uses the same lookup, but requires media scope.
        if expected_page is None:
            return {"items": []}
        return await self.scan_community(expected_page)

    async def check_folder(self):
        try:
            return await asyncio.to_thread(folder_status)
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def save_image(self, raw, preview, title=""):
        try:
            return await asyncio.to_thread(save, raw, preview, destination(), title)
        except Exception as e:
            return {"ok": False, "error": str(e)}
