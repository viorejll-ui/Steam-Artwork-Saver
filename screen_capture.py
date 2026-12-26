"""One explicit local Gamescope screenshot; no recording, network or system edits."""
import datetime
import json
import signal
import os
import pwd
import re
import stat
import struct
import subprocess
import socket
import sys
import tempfile
import time
from pathlib import Path

PNG=b"\x89PNG\r\n\x1a\n"
IEND=b"\x00\x00\x00\x00IEND\xaeB\x60\x82"
MAX_BYTES=60*1024*1024

def session_user():
    try:
        return pwd.getpwnam("deck")
    except KeyError:
        return pwd.getpwuid(os.geteuid())

def system_bin(name):
    for folder in ("/usr/bin","/bin","/usr/sbin","/sbin"):
        p=Path(folder)/name
        if p.is_file() and os.access(p,os.X_OK):
            return str(p)
    return None

def run_session(args,user,env,timeout=3):
    """Run fixed system executables as the active session user, without PAM
    clearing XDG_RUNTIME_DIR or overwriting the caller-supplied environment."""
    options={}
    if os.geteuid()==0 and user.pw_uid!=0:
        options={"user":user.pw_uid,"group":user.pw_gid,
                 "extra_groups":os.getgrouplist(user.pw_name,user.pw_gid)}
    return subprocess.run(list(args),env=env,cwd=user.pw_dir,capture_output=True,
                          text=True,timeout=timeout,check=False,**options)

SESSION_KEYS={"GAMESCOPE_WAYLAND_DISPLAY","WAYLAND_DISPLAY","DISPLAY","XDG_RUNTIME_DIR",
              "XAUTHORITY","PIPEWIRE_REMOTE","PIPEWIRE_RUNTIME_DIR","XDG_SESSION_TYPE",
              "XDG_CURRENT_DESKTOP","XDG_SESSION_DESKTOP","DESKTOP_SESSION"}
KDE_PROCESSES=("plasmashell","kwin_x11","kwin_wayland")

def read_session_coordinates(p,user):
    """Read only allowlisted display identifiers, never environment secrets."""
    try:
        if p.stat().st_uid!=user.pw_uid:return None
        name=(p/"comm").read_text().strip()
        if name not in ("steam",*KDE_PROCESSES):return None
        exe=Path(os.readlink(p/"exe"))
        if not exe.is_absolute() or exe.name!=name:return None
        with (p/"environ").open("rb") as f:raw=f.read(256*1024)
        values={}
        for part in raw.split(b"\0"):
            k,sep,v=part.partition(b"=")
            if sep:
                key=k.decode(errors="replace")
                if key in SESSION_KEYS:values[key]=v.decode(errors="replace")
        safe={}
        for key in ("GAMESCOPE_WAYLAND_DISPLAY","WAYLAND_DISPLAY"):
            val=values.get(key,"")
            pattern=r"(?:/run/user/\d+/)?gamescope-\d+" if key=="GAMESCOPE_WAYLAND_DISPLAY" else r"(?:/run/user/\d+/)?(?:wayland|gamescope)-\d+"
            if re.fullmatch(pattern,val):safe[key]=val
        if re.fullmatch(r":\d+(?:\.\d+)?",values.get("DISPLAY","")):
            safe["DISPLAY"]=values["DISPLAY"].split(".")[0]
        for key in ("XDG_RUNTIME_DIR","PIPEWIRE_RUNTIME_DIR"):
            val=values.get(key,"")
            if not val:continue
            q=Path(val)
            if q.is_absolute() and q.is_dir() and q.stat().st_uid==user.pw_uid:safe[key]=val
        auth=values.get("XAUTHORITY","")
        if auth and Path(auth).is_absolute() and Path(auth).is_file() and Path(auth).stat().st_uid==user.pw_uid:
            safe["XAUTHORITY"]=auth
        remote=values.get("PIPEWIRE_REMOTE","")
        if re.fullmatch(r"pipewire-[A-Za-z0-9_-]+",remote):safe["PIPEWIRE_REMOTE"]=remote
        typ=values.get("XDG_SESSION_TYPE","").lower()
        if typ in ("wayland","x11"):safe["XDG_SESSION_TYPE"]=typ
        desktop=" ".join(values.get(k,"") for k in ("XDG_CURRENT_DESKTOP","XDG_SESSION_DESKTOP","DESKTOP_SESSION")).lower()
        if "GAMESCOPE_WAYLAND_DISPLAY" in safe:
            safe["_SAS_SESSION"]="gamescope"
        elif name in KDE_PROCESSES or "kde" in desktop or "plasma" in desktop:
            safe["_SAS_SESSION"]="desktop"
            safe["XDG_CURRENT_DESKTOP"]="KDE"
            if name=="kwin_x11":safe.setdefault("XDG_SESSION_TYPE","x11")
            if name=="kwin_wayland":safe.setdefault("XDG_SESSION_TYPE","wayland")
        return name,safe
    except (OSError,ValueError):
        return None

def session_coordinates(user,proc_root=Path("/proc")):
    """Prefer Steam's active session; otherwise use unique live KDE session.
    A KDE process is not enough to override a Steam Gamescope session."""
    steam=[];kde=[]
    try:processes=list(proc_root.iterdir())
    except OSError:return {},{}
    for p in processes:
        if not p.name.isdigit():continue
        info=read_session_coordinates(p,user)
        if not info:continue
        name,safe=info
        if name=="steam":
            if safe.get("_SAS_SESSION"):steam.append(safe)
        else:kde.append(safe)
    unique={tuple(sorted(c.items())) for c in steam}
    steam_env=dict(next(iter(unique))) if len(unique)==1 else {}
    # KWin and plasmashell can supply complementary display/auth data. Do not
    # select a desktop if their actual display/session values conflict.
    kde_env={}
    keys=set().union(*(c.keys() for c in kde)) if kde else set()
    conflict=False
    for key in keys:
        choices={c[key] for c in kde if key in c}
        if len(choices)==1:kde_env[key]=next(iter(choices))
        elif key in ("DISPLAY","WAYLAND_DISPLAY","XDG_RUNTIME_DIR","XDG_SESSION_TYPE"):
            conflict=True
    if conflict:kde_env={}
    if steam_env.get("_SAS_SESSION")=="desktop":
        # Desktop Steam may omit XAUTHORITY or WAYLAND_DISPLAY.
        return {**kde_env,**steam_env},kde_env
    return steam_env,kde_env

def screen_environment(user):
    runtime=Path("/run/user")/str(user.pw_uid)
    env={"PATH":"/usr/bin:/bin:/usr/sbin:/sbin","HOME":user.pw_dir,"USER":user.pw_name,
         "LOGNAME":user.pw_name,"LANG":"C","XDG_RUNTIME_DIR":str(runtime),
         "DISPLAY":":0"}
    auth=Path(user.pw_dir)/".Xauthority"
    if auth.is_file():env["XAUTHORITY"]=str(auth)
    steam,kde=session_coordinates(user)
    env.update(steam)
    if kde and not steam:
        # Keep a KDE candidate for use only if no Gamescope process is found.
        env["_SAS_DESKTOP_CANDIDATE"]=json.dumps(kde)
    runtime=Path(env["XDG_RUNTIME_DIR"])
    env["DBUS_SESSION_BUS_ADDRESS"]="unix:path="+str(runtime/"bus")
    if env.get("_SAS_SESSION")!="desktop":
        sockets=wayland_socket_paths(env,user)
        sock=env.get("GAMESCOPE_WAYLAND_DISPLAY") or (sockets[0].name if sockets else "gamescope-0")
        env.update({"GAMESCOPE_WAYLAND_DISPLAY":sock,"WAYLAND_DISPLAY":sock})
    return env

def select_desktop(env,pid):
    if env.get("_SAS_SESSION")=="desktop":return env
    if pid or env.get("_SAS_SESSION")=="gamescope":return None
    if not env.get("_SAS_DESKTOP_CANDIDATE"):return None
    try:
        kde=json.loads(env["_SAS_DESKTOP_CANDIDATE"])
        candidate={**env,**kde}
        candidate.pop("GAMESCOPE_WAYLAND_DISPLAY",None)
        if "WAYLAND_DISPLAY" not in kde:candidate.pop("WAYLAND_DISPLAY",None)
        candidate["DBUS_SESSION_BUS_ADDRESS"]="unix:path="+str(Path(candidate["XDG_RUNTIME_DIR"])/"bus")
        return candidate
    except (ValueError,TypeError,KeyError):return None

def spectacle_capture(user,env,path):
    spectacle=system_bin("spectacle")
    if not spectacle:raise OSError("KDE Spectacle не установлен")
    session_env={k:v for k,v in env.items() if not k.startswith("_SAS_")}
    typ=session_env.get("XDG_SESSION_TYPE")
    if typ=="wayland":
        session_env["QT_QPA_PLATFORM"]="wayland"
        # On Plasma Wayland, a session socket may be omitted from Steam's
        # environment (Xwayland client); use only an unambiguous KDE socket.
        if not session_env.get("WAYLAND_DISPLAY"):
            runtime=Path(session_env["XDG_RUNTIME_DIR"])
            sockets=[]
            for q in runtime.glob("wayland-*"):
                try:
                    if re.fullmatch(r"wayland-\d+",q.name) and q.stat().st_uid==user.pw_uid and stat.S_ISSOCK(q.stat().st_mode):sockets.append(q.name)
                except OSError:pass
            if len(sockets)==1:session_env["WAYLAND_DISPLAY"]=sockets[0]
    elif typ=="x11":
        session_env["QT_QPA_PLATFORM"]="xcb"
        session_env.pop("WAYLAND_DISPLAY",None)
    try:
        res=run_session([spectacle,"--background","--nonotify","--fullscreen","--delay","0","--output",str(path)],user,session_env,8)
    except subprocess.TimeoutExpired:
        image=read_png(path,user.pw_uid)
        if image:return image
        raise OSError("Spectacle не ответил")
    if res.returncode!=0:
        raise OSError("Spectacle: "+concise_error(res))
    image=wait_png(path,user.pw_uid,3)
    if not image:raise OSError("Spectacle не вернул PNG")
    return image

def desktop_capture(user,env,folder):
    """Only capture the desktop the user is operating. On Wayland, a
    successful X11 grab could omit native windows, so never use that fallback."""
    try:
        return spectacle_capture(user,env,folder/"screen.png"),"KDE Spectacle"
    except (OSError,ValueError,subprocess.TimeoutExpired) as first:
        if env.get("XDG_SESSION_TYPE")!="x11":raise
        ffmpeg=system_bin("ffmpeg")
        display=env.get("DISPLAY","")
        if not ffmpeg or not re.fullmatch(r":\d+(?:\.\d+)?",display):raise
        path=folder/"x11.png"
        session_env={k:v for k,v in env.items() if not k.startswith("_SAS_")}
        try:
            # FFmpeg's x11grab defaults to the full root window. One frame,
            # no audio, no recording, no network and no mouse pointer.
            res=run_session([ffmpeg,"-nostdin","-hide_banner","-loglevel","error","-f","x11grab",
                             "-draw_mouse","0","-i",display,"-frames:v","1","-c:v","png",
                             "-threads","1","-y",str(path)],user,session_env,6)
            if res.returncode!=0:raise OSError(concise_error(res))
            image=read_png(path,user.pw_uid)
            if not image:raise OSError("нет PNG")
            return image,"KDE X11"
        except (OSError,subprocess.TimeoutExpired) as second:
            raise OSError(f"{first}; X11: {second}") from second

def validated_gamescope(pid,user,proc_root=Path("/proc"),require_exe=True):
    """Only the running Gamescope executable belonging to the Deck session."""
    if not isinstance(pid,int) or pid<=1:return False
    p=proc_root/str(pid)
    try:
        if p.stat().st_uid not in (user.pw_uid,0):return False
        if (p/"comm").read_text().strip() not in ("gamescope","gamescope-wl"):return False
        try:
            exe=Path(os.readlink(p/"exe"))
        except PermissionError:
            # Read-only discovery may see the process name but not its exe.
            # Sending a signal always requires verification of the executable.
            return not require_exe
        return exe.is_absolute() and exe.name=="gamescope"
    except OSError:
        return False

def gamescope_pids(user,proc_root=Path("/proc")):
    try:return sorted(int(p.name) for p in proc_root.iterdir()
                      if p.name.isdigit() and validated_gamescope(int(p.name),user,proc_root,require_exe=False))[:12]
    except OSError:return []

def active_gamescope_pid(user,env):
    pids=gamescope_pids(user)
    if not pids:return None
    if len(pids)==1:return pids[0]
    wanted=Path(env.get("GAMESCOPE_WAYLAND_DISPLAY","")).name
    listeners=[pid for pid in pids if any(p.name==wanted for p in compositor_listeners(pid,user))]
    if len(listeners)==1:return listeners[0]
    tool=system_bin("xprop")
    if tool:
        for e in display_environments(user,env):
            try:
                reply=run_session([tool,"-root","GAMESCOPE_PID"],user,e,1.5)
                match=re.search(r"GAMESCOPE_PID\([^)]*\)\s*=\s*(\d+)",reply.stdout)
                if reply.returncode==0 and match and int(match.group(1)) in pids:
                    return int(match.group(1))
            except (OSError,subprocess.TimeoutExpired):
                continue
    return None

def env_pid(env):
    try:return int(env.get("_SAS_GAMESCOPE_PID","0")) or None
    except ValueError:return None

def compositor_listeners(pid,user,proc_root=Path("/proc")):
    """List only listening Wayland sockets actually held by Gamescope.
    /proc/PID/root sees the compositor's filesystem rather than Decky's."""
    if not validated_gamescope(pid,user,proc_root,require_exe=False):return []
    proc=proc_root/str(pid)
    try:
        inodes=set()
        for fd in (proc/"fd").iterdir():
            try:
                match=re.fullmatch(r"socket:\[(\d+)\]",os.readlink(fd))
                if match:inodes.add(match.group(1))
            except OSError:pass
        found=[]
        for line in (proc/"net/unix").read_text().splitlines()[1:]:
            fields=line.split(maxsplit=7)
            if len(fields)!=8 or fields[6] not in inodes or fields[4]!="0001":continue
            if not (int(fields[3],16)&0x10000):continue
            original=Path(fields[7])
            if not original.is_absolute() or not re.fullmatch(r"gamescope-\d+",original.name):continue
            for candidate in (proc/"root"/str(original).lstrip("/"),original):
                try:
                    st=candidate.lstat()
                    if stat.S_ISSOCK(st.st_mode) and st.st_uid in (user.pw_uid,0):
                        found.append(candidate)
                except OSError:pass
        return found
    except (OSError,ValueError):
        return []

def wayland_socket_paths(env,user):
    paths=[]
    pid=env_pid(env)
    if pid:paths.extend(compositor_listeners(pid,user))
    runtime=Path(env.get("XDG_RUNTIME_DIR","/run/user/"+str(user.pw_uid)))
    wanted=env.get("GAMESCOPE_WAYLAND_DISPLAY","")
    if re.fullmatch(r"(?:/run/user/\d+/)?gamescope-\d+",wanted):paths.append(runtime/Path(wanted))
    try:
        paths.extend(sorted((p for p in runtime.iterdir() if re.fullmatch(r"gamescope-\d+",p.name)),
                            key=lambda p:int(p.name.split("-")[-1])))
    except OSError:pass
    selected=[]
    seen=set()
    for path in paths:
        try:
            st=path.lstat()
            identity=(st.st_dev,st.st_ino)
            if identity not in seen and stat.S_ISSOCK(st.st_mode) and st.st_uid in (user.pw_uid,0):
                seen.add(identity);selected.append(path)
        except OSError:pass
    return selected[:2]

def concise_error(result):
    msg=" ".join((getattr(result,"stderr","") or getattr(result,"stdout","") or "").split())
    return f"код {result.returncode}"+(": "+msg[:180] if msg else "")

# Tiny, self-contained client for Valve's Gamescope screenshot-only protocol.
# Wayland framing: object id, (byte length << 16 | opcode), aligned payload.
def wl_uint(*values):
    return struct.pack("="+("I"*len(values)),*values)

def wl_string(value):
    data=str(value).encode("utf-8")+b"\0"
    return wl_uint(len(data))+data+b"\0"*((-len(data))%4)

def wl_read_string(data,offset):
    if offset+4>len(data):raise OSError("Wayland: неверная строка")
    n=struct.unpack_from("=I",data,offset)[0]
    offset+=4
    if n<1 or offset+n>len(data) or data[offset+n-1]!=0:
        raise OSError("Wayland: неверная строка")
    return data[offset:offset+n-1].decode("utf-8",errors="replace"),offset+((n+3)&~3)

def wl_message(obj,opcode,payload=b""):
    return wl_uint(obj,((8+len(payload))<<16)|opcode)+payload

class WaylandWire:
    def __init__(self,sock):
        self.sock=sock
        self.buffer=bytearray()
    def send(self,obj,opcode,payload=b""):
        self.sock.sendall(wl_message(obj,opcode,payload))
    def receive(self,deadline):
        while True:
            if len(self.buffer)>=8:
                obj,header=struct.unpack_from("=II",self.buffer)
                size=header>>16
                if size<8 or size%4:raise OSError("Wayland: неверный пакет")
                if len(self.buffer)>=size:
                    payload=bytes(self.buffer[8:size])
                    del self.buffer[:size]
                    opcode=header&0xffff
                    if obj==1 and opcode==0:
                        try:
                            message,_=wl_read_string(payload,8)
                        except OSError:
                            message="ошибка протокола"
                        raise OSError("Wayland: "+message[:180])
                    return obj,opcode,payload
            remain=deadline-time.monotonic()
            if remain<=0:raise TimeoutError("Wayland: нет ответа")
            self.sock.settimeout(remain)
            data=self.sock.recv(65536)
            if not data:raise OSError("Wayland: соединение закрыто")
            self.buffer.extend(data)

def request_wayland_screenshot(socket_path,path,uid,timeout=4):
    # Only registry + gamescope_control v3 + take_screenshot(type=3, flags=0).
    # No keyboard events, recording, portal, or other Wayland interfaces.
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
        conn.settimeout(min(timeout,1.5))
        conn.connect(str(socket_path))
        wire=WaylandWire(conn)
        deadline=time.monotonic()+timeout
        wire.send(1,1,wl_uint(2)) # wl_display.get_registry
        wire.send(1,0,wl_uint(3)) # wl_display.sync
        global_name=None
        version=0
        while True:
            obj,opcode,data=wire.receive(deadline)
            if obj==3 and opcode==0:break
            if obj==2 and opcode==0:
                name=struct.unpack_from("=I",data)[0]
                interface,offset=wl_read_string(data,4)
                advertised=struct.unpack_from("=I",data,offset)[0]
                if interface=="gamescope_control":
                    global_name,version=name,advertised
        if global_name is None or version<3:
            raise OSError(f"gamescope_control v{version}: снимки недоступны")
        conn.settimeout(max(.1,deadline-time.monotonic()))
        wire.send(2,0,wl_uint(global_name)+wl_string("gamescope_control")+wl_uint(3,4))
        # gamescope_control: destroy=0, set_app_target_refresh_cycle=1,
        # take_screenshot=2 in protocol v3.
        wire.send(4,2,wl_string(str(path))+wl_uint(3,0))
        while True:
            image=read_png(path,uid)
            if image:return image
            now=time.monotonic()
            if now>=deadline:raise OSError("gamescope_control: PNG не получен")
            try:
                wire.receive(min(deadline,now+.12))
            except TimeoutError:
                continue

def wayland_capture(user,env,path):
    sockets=wayland_socket_paths(env,user)
    if not sockets:raise OSError("нет сокета gamescope-N")
    errors=[]
    for sock in sockets:
        try:
            # If Decky runs as root, request under the actual session UID.
            python=system_bin("python3") or system_bin("python")
            if str(sock).startswith("/proc/"):
                return request_wayland_screenshot(sock,path,user.pw_uid)
            if os.geteuid()==0 and user.pw_uid!=0 and python:
                res=run_session([python,str(Path(__file__).resolve()),"--wayland-screenshot",str(sock),str(path)],user,env,6)
                if res.returncode!=0:raise OSError(concise_error(res))
                image=read_png(path,user.pw_uid)
                if not image:raise OSError("Wayland: снимок не записан")
                return image
            return request_wayland_screenshot(sock,path,user.pw_uid)
        except (OSError,ValueError,struct.error,subprocess.TimeoutExpired) as e:
            errors.append(sock.name+": "+str(e)[:160])
    raise OSError("; ".join(errors))

def read_png(path,uid):
    """Read only a complete regular PNG owned by the session user."""
    fd=None
    try:
        fd=os.open(path,os.O_RDONLY|os.O_CLOEXEC|os.O_NOFOLLOW|os.O_NONBLOCK)
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid not in (uid,os.geteuid()) or not 45<=st.st_size<=MAX_BYTES:
            return None
        with os.fdopen(fd,"rb") as f:
            fd=None
            data=f.read(MAX_BYTES+1)
        if len(data)!=st.st_size or not data.startswith(PNG) or data[12:16]!=b"IHDR" or not data.endswith(IEND):
            return None
        w,h=struct.unpack(">II",data[16:24])
        if not (0<w<=16384 and 0<h<=16384):
            return None
        return data,w,h
    except (OSError,ValueError,struct.error):
        return None
    finally:
        if fd is not None:os.close(fd)

def wait_png(path,uid,seconds=4):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        result=read_png(path,uid)
        if result:return result
        time.sleep(.10)
    return None

def candidate_files(root=Path("/tmp")):
    result={}
    try:
        for path in root.glob("gamescope*.png"):
            if not re.fullmatch(r"gamescope(?:_[0-9T:_.-]+)?\.png",path.name):
                continue
            try:
                st=path.lstat()
                if stat.S_ISREG(st.st_mode):
                    result[path]=(st.st_dev,st.st_ino,st.st_mtime_ns,st.st_size)
            except OSError:pass
    except OSError:pass
    return result

def compositor_tmp_dirs(pid,user):
    dirs=[]
    if pid and validated_gamescope(pid,user,require_exe=False):
        dirs.append(Path("/proc")/str(pid)/"root/tmp")
    dirs.append(Path("/tmp"))
    return dirs

def snapshot_pngs(dirs):
    files={}
    for root in dirs:files.update(candidate_files(root))
    return files

def wait_fresh_png(dirs,before,uid,seconds=4):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        changed={}
        for path,state in snapshot_pngs(dirs).items():
            if before.get(path)!=state:
                # The same file can appear through /tmp and /proc/PID/root/tmp.
                changed.setdefault(state[:2],[]).append(path)
        if len(changed)>1:raise OSError("одновременно появилось несколько новых снимков")
        if changed:
            for path in next(iter(changed.values())):
                image=read_png(path,uid)
                if image:return image
        time.sleep(.07)
    return None

def send_screenshot_signal(pid,user):
    # Valve implements screenshots as SIGUSR2. Never signal an unknown
    # process, a process with the default signal action, or a recycled PID.
    if not validated_gamescope(pid,user):
        raise OSError(f"PID {pid}: исполняемый файл Gamescope не подтверждён")
    if not hasattr(os,"pidfd_open") or not hasattr(signal,"pidfd_send_signal"):
        raise OSError("pidfd недоступен")
    fd=os.pidfd_open(pid,0)
    try:
        if not validated_gamescope(pid,user):raise OSError("процесс Gamescope сменился")
        status=(Path("/proc")/str(pid)/"status").read_text()
        match=re.search(r"^SigCgt:\s*([0-9a-fA-F]+)",status,re.M)
        if not match or not int(match.group(1),16)&(1<<(signal.SIGUSR2-1)):
            raise OSError("SIGUSR2 не обрабатывается Gamescope")
        signal.pidfd_send_signal(fd,signal.SIGUSR2)
    finally:
        os.close(fd)

def signal_capture(user,env):
    pid=env_pid(env)
    if not pid:raise OSError("Gamescope не определён (кандидаты: "+(",".join(map(str,gamescope_pids(user))) or "нет")+")")
    dirs=compositor_tmp_dirs(pid,user)
    before=snapshot_pngs(dirs)
    send_screenshot_signal(pid,user)
    image=wait_fresh_png(dirs,before,user.pw_uid,3.8)
    if image:return image
    raise OSError(f"PID {pid}: запрос SIGUSR2 отправлен, нового PNG нет в /tmp Gamescope")


def display_environments(user,env):
    # Xwayland may have a separate authority file, not ~/.Xauthority.
    # Inspect only the active user's Xwayland command line; never read cookies.
    auths={}
    try:
        for proc in Path("/proc").iterdir():
            if not proc.name.isdigit():continue
            try:
                if proc.stat().st_uid!=user.pw_uid or (proc/"comm").read_text().strip()!="Xwayland":continue
                args=(proc/"cmdline").read_bytes().decode(errors="replace").split("\0")
                display=next((x for x in args if re.fullmatch(r":\d+",x)),None)
                if display and "-auth" in args:
                    i=args.index("-auth")+1
                    if i<len(args) and Path(args[i]).is_absolute() and Path(args[i]).is_file():
                        auths[display]=args[i]
            except OSError:
                continue
    except OSError:
        pass
    displays={":0",":1",*auths}
    if re.fullmatch(r":\d+",env.get("DISPLAY","")):
        displays.add(env["DISPLAY"])
    for p in Path("/tmp/.X11-unix").glob("X*"):
        if re.fullmatch(r"X\d+",p.name):displays.add(":"+p.name[1:])
    for display in sorted(displays,key=lambda d:(d!=env.get("DISPLAY"),int(d[1:])))[:6]:
        e={**env,"DISPLAY":display}
        if display in auths:e["XAUTHORITY"]=auths[display]
        yield e

def xprop_capture(user,env):
    tool=system_bin("xprop")
    if not tool:raise OSError("xprop отсутствует")
    deadline=time.monotonic()+10
    errors=[]
    for e in display_environments(user,env):
        if time.monotonic()>=deadline:break
        display=e["DISPLAY"]
        try:
            probe=run_session([tool,"-root","GAMESCOPE_PID","GAMESCOPE_FOCUSED_APP","GAMESCOPECTRL_BASELAYER_APPID"],user,e,2)
            if probe.returncode!=0:
                errors.append(display+": "+concise_error(probe))
                continue
            if not re.search(r"GAMESCOPE(?:_PID|_FOCUSED_APP|CTRL_BASELAYER_APPID)\([^)]*\)\s*=",probe.stdout):
                errors.append(display+": не Gamescope")
                continue
            # 32-bit CARDINAL on a real Gamescope X server.
            match=re.search(r"GAMESCOPE_PID\([^)]*\)\s*=\s*(\d+)",probe.stdout)
            pid=int(match.group(1)) if match else env_pid(env)
            dirs=compositor_tmp_dirs(pid,user)
            before=snapshot_pngs(dirs)
            atom="GAMESCOPECTRL_DEBUG_REQUEST_SCREENSHOT"
            res=run_session([tool,"-root","-f",atom,"32c","-set",atom,"3"],user,e,2)
            if res.returncode!=0:
                errors.append(display+": "+concise_error(res))
                continue
            image=wait_fresh_png(dirs,before,user.pw_uid,min(3.0,max(.1,deadline-time.monotonic())))
            if image:return image
            try:
                ack=run_session([tool,"-root",atom],user,e,1)
                consumed=atom+"(" not in ack.stdout or "not found" in ack.stdout.lower()
                errors.append(display+": "+("запрос обработан" if consumed else "запрос остался в X11")+", PNG нет")
            except (OSError,subprocess.TimeoutExpired):
                errors.append(display+": нет нового PNG")
        except (subprocess.TimeoutExpired,OSError) as exc:
            errors.append(display+": "+str(exc)[:100])
    raise OSError("Gamescope X11: "+("; ".join(errors)[:280] or "нет дисплея"))

def pipewire_node(dump,pid=None):
    nodes=[]
    clients={}
    objects=[o for o in dump if isinstance(o,dict)] if isinstance(dump,list) else []
    for obj in objects:
        if obj.get("type")!="PipeWire:Interface:Client":continue
        props=obj.get("info",{}).get("props",{})
        clients[str(obj.get("id",""))]=str(props.get("application.process.id",props.get("pipewire.sec.pid","")))
    for obj in objects:
        if obj.get("type")!="PipeWire:Interface:Node":continue
        props=obj.get("info",{}).get("props",{})
        if props.get("node.name")!="gamescope" or props.get("media.class")!="Video/Source":continue
        serial=str(props.get("object.serial",""))
        owner=str(props.get("application.process.id","")) or clients.get(str(props.get("client.id","")),"")
        if re.fullmatch(r"\d+",serial):nodes.append((serial,owner))
    matching=[serial for serial,owner in nodes if pid and owner==str(pid)]
    if len(matching)==1:return matching[0]
    if len(nodes)==1 and (not pid or not nodes[0][1] or nodes[0][1]==str(pid)):return nodes[0][0]
    return None

def pipewire_capture(user,env,path):
    dump_bin=system_bin("pw-dump")
    gst=system_bin("gst-launch-1.0")
    if not dump_bin or not gst:raise OSError("PipeWire: pw-dump / gst-launch отсутствует")
    info=run_session([dump_bin],user,env,2.5)
    if info.returncode!=0:raise OSError("PipeWire: "+concise_error(info))
    try:node=pipewire_node(json.loads(info.stdout),env_pid(env))
    except (ValueError,TypeError,AttributeError):node=None
    if node is None:raise OSError("PipeWire: нет однозначного видеоисточника Gamescope")
    # Exactly one frame from Gamescope; no audio, camera, or recording.
    res=run_session([gst,"-q","pipewiresrc","target-object="+node,"num-buffers=1",
                     "!","videoconvert","!","pngenc","snapshot=true","!","filesink","location="+str(path)],
                    user,env,5)
    if res.returncode!=0:raise OSError("PipeWire: "+concise_error(res))
    image=read_png(path,user.pw_uid)
    if image:return image
    raise OSError("PipeWire: PNG не записан")

def ensure_directory(directory,user):
    existed=directory.exists()
    directory.mkdir(parents=True,exist_ok=True)
    if os.geteuid()==0 and not existed:
        # Only the directory just created by this request, not old folders.
        os.chown(directory,user.pw_uid,user.pw_gid)
    return directory

def check_write(directory,user):
    ensure_directory(directory,user)
    fd,probe=tempfile.mkstemp(prefix=".write-test-",dir=directory)
    try:
        with os.fdopen(fd,"wb") as file:
            file.write(b"ok")
    finally:
        os.unlink(probe)
    return directory

def write_result(directory,image,user,method):
    data,w,h=image
    ensure_directory(directory,user)
    stem=datetime.datetime.now().strftime("Screenshot_%Y-%m-%d_%H-%M-%S")
    fd,temporary=tempfile.mkstemp(prefix=".screenshot-",suffix=".png",dir=directory)
    try:
        with os.fdopen(fd,"wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
            if os.geteuid()==0:os.fchown(file.fileno(),user.pw_uid,user.pw_gid)
        for i in range(1000):
            path=directory/(stem+(f"_{i}" if i else "")+".png")
            try:
                os.link(temporary,path)
                return {"ok":True,"path":str(path),"size":len(data),"width":w,"height":h,"method":method}
            except FileExistsError:
                continue
        raise OSError("Слишком много одинаковых имён")
    finally:
        os.unlink(temporary)

def capture(directory):
    user=session_user()
    try:
        check_write(directory,user)
    except OSError as e:
        return {"ok":False,"error":"Папка скриншотов: "+str(e)}
    env=screen_environment(user)
    pid=None if env.get("_SAS_SESSION")=="desktop" else active_gamescope_pid(user,env)
    desktop=select_desktop(env,pid)
    if desktop is not None:
        # Big Picture launched from KDE is an ordinary desktop application,
        # not a Gamescope session. Avoid all irrelevant Gamescope requests.
        try:
            runtime=Path(desktop.get("XDG_RUNTIME_DIR","/tmp"))
            parent=runtime if runtime.is_dir() else Path("/tmp")
            with tempfile.TemporaryDirectory(prefix="sas-desktop-",dir=parent) as tmp:
                if os.geteuid()==0:os.chown(tmp,user.pw_uid,user.pw_gid)
                image,method=desktop_capture(user,desktop,Path(tmp))
                return write_result(directory,image,user,method)
        except (OSError,ValueError,subprocess.TimeoutExpired) as e:
            return {"ok":False,"error":f"Big Picture / KDE ({desktop.get('XDG_SESSION_TYPE','?')}, DISPLAY {desktop.get('DISPLAY','?')}): {e}"}
    if pid:env["_SAS_GAMESCOPE_PID"]=str(pid)
    errors=[]
    runtime=Path(env.get("XDG_RUNTIME_DIR","/tmp"))
    parent=runtime if runtime.is_dir() else Path("/tmp")
    try:
        with tempfile.TemporaryDirectory(prefix="sas-screen-",dir=parent) as tmp:
            if os.geteuid()==0:os.chown(tmp,user.pw_uid,user.pw_gid)
            path=Path(tmp)/"screen.png"
            # Prefer the exact full-composition Wayland protocol. Capture
            # starts immediately; do not wait/sleep before the request.
            try:
                image=wayland_capture(user,env,path)
            except (OSError,ValueError,struct.error,subprocess.TimeoutExpired) as e:
                errors.append("Wayland: "+str(e)[:220])
            else:
                try:return write_result(directory,image,user,"Gamescope Wayland")
                except OSError as e:return {"ok":False,"error":"Запись PNG: "+str(e)}
            # This path bypasses both the refused socket and unconsumed X11
            # property. Read Gamescope's own /tmp, not only Decky's /tmp.
            try:
                image=signal_capture(user,env)
            except (OSError,ValueError) as e:
                errors.append("SIGUSR2: "+str(e)[:160])
            else:
                try:return write_result(directory,image,user,"Gamescope SIGUSR2")
                except OSError as e:return {"ok":False,"error":"Запись PNG: "+str(e)}
            ctl=system_bin("gamescopectl")
            if ctl:
                # A separate output path prevents accepting a late/stale
                # file from a different capture mechanism.
                path=Path(tmp)/"ctl.png"
                try:
                    res=run_session([ctl,"screenshot",str(path),"3"],user,env,3)
                    image=wait_png(path,user.pw_uid,3) if res.returncode==0 else None
                    if image:
                        try:return write_result(directory,image,user,"gamescopectl")
                        except OSError as e:return {"ok":False,"error":"Запись PNG: "+str(e)}
                    errors.append("gamescopectl: "+("нет PNG" if res.returncode==0 else concise_error(res)))
                except (OSError,subprocess.TimeoutExpired) as e:
                    errors.append("gamescopectl: "+str(e)[:120])
            else:
                errors.append("gamescopectl не найден")
            try:
                image=xprop_capture(user,env)
            except (OSError,subprocess.TimeoutExpired) as e:
                errors.append(str(e)[:300])
            else:
                try:return write_result(directory,image,user,"Gamescope X11")
                except OSError as e:return {"ok":False,"error":"Запись PNG: "+str(e)}
            try:
                image=pipewire_capture(user,env,Path(tmp)/"pipewire.png")
            except (OSError,ValueError,subprocess.TimeoutExpired) as e:
                errors.append(str(e)[:180])
            else:
                try:return write_result(directory,image,user,"Gamescope PipeWire")
                except OSError as e:return {"ok":False,"error":"Запись PNG: "+str(e)}
    except OSError as e:
        errors.append("Временная папка / запись: "+str(e)[:150])
    name="нет"
    if pid:
        try:name=(Path("/proc")/str(pid)/"comm").read_text().strip()
        except OSError:name="?"
    prefix=f"PID: {pid or 'нет'} ({name}); DISPLAY: {env.get('DISPLAY','?')}; сокет: {Path(env.get('GAMESCOPE_WAYLAND_DISPLAY','?')).name}. "
    return {"ok":False,"error":prefix+"; ".join(errors)}

if __name__=="__main__":
    # Invoked exclusively for a single explicit screenshot under the Deck user.
    if len(sys.argv)!=4 or sys.argv[1]!="--wayland-screenshot":
        sys.exit(2)
    try:
        request_wayland_screenshot(Path(sys.argv[2]),Path(sys.argv[3]),os.geteuid())
    except (OSError,ValueError,struct.error) as error:
        print(str(error),file=sys.stderr)
        sys.exit(1)
