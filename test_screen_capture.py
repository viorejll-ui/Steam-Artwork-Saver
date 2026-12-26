import os
import json
import signal
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import screen_capture as sc

def chunk(tag,data):
    return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data)&0xffffffff)

def png():
    return sc.PNG+chunk(b"IHDR",struct.pack(">IIBBBBB",2,3,8,2,0,0,0))+chunk(b"IDAT",zlib.compress((b"\x00"+b"\xff\x00\x00"*2)*3))+sc.IEND

class TestScreenCapture(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.user=SimpleNamespace(pw_uid=os.geteuid(),pw_gid=os.getegid(),pw_name="test",pw_dir=str(self.root))
        self.image=(png(),2,3)
    def test_png_only_complete_regular_files(self):
        p=self.root/"capture.png"
        p.write_bytes(png()[:-12])
        self.assertIsNone(sc.read_png(p,self.user.pw_uid))
        p.write_bytes(png())
        self.assertEqual(sc.read_png(p,self.user.pw_uid),self.image)
        link=self.root/"link.png";link.symlink_to(p)
        self.assertIsNone(sc.read_png(link,self.user.pw_uid))
    def test_no_overwrites_folder_creation(self):
        target=self.root/"Pictures"/"Steam Screenshots"
        a=sc.write_result(target,self.image,self.user,"test")
        b=sc.write_result(target,self.image,self.user,"test")
        self.assertTrue(a["ok"] and b["ok"])
        self.assertNotEqual(a["path"],b["path"])
        self.assertEqual(Path(a["path"]).read_bytes(),png())
        self.assertEqual(len(list(target.iterdir())),2)
    def test_native_wayland_screenshot_wire(self):
        # The sandbox denies Unix sockets, so feed fragmented real protocol
        # messages through a fake transport and validate every sent request.
        path=self.root/"capture.png"
        sockpath=self.root/"gamescope-0"
        expected=[
            sc.wl_message(1,1,sc.wl_uint(2)),
            sc.wl_message(1,0,sc.wl_uint(3)),
            sc.wl_message(2,0,sc.wl_uint(42)+sc.wl_string("gamescope_control")+sc.wl_uint(3,4)),
            sc.wl_message(4,2,sc.wl_string(path)+sc.wl_uint(3,0))
        ]
        registry=sc.wl_message(2,0,sc.wl_uint(42)+sc.wl_string("gamescope_control")+sc.wl_uint(3))+sc.wl_message(3,0,sc.wl_uint(123))
        test=self
        class Transport:
            def __init__(self):self.pending=bytearray(registry);self.sent=[]
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def settimeout(self,t):pass
            def connect(self,p):test.assertEqual(p,str(sockpath))
            def sendall(self,data):
                test.assertEqual(data,expected[len(self.sent)])
                self.sent.append(data)
                if len(self.sent)==4:path.write_bytes(png())
            def recv(self,n):
                # Deliberately split header/payload into irregular pieces.
                chunk=bytes(self.pending[:5]);del self.pending[:5]
                return chunk
        transport=Transport()
        with patch.object(sc.socket,"socket",return_value=transport):
            self.assertEqual(sc.request_wayland_screenshot(sockpath,path,self.user.pw_uid,timeout=2),self.image)
        self.assertEqual(transport.sent,expected)
    def test_wayland_capture_preferred_and_writes_folder(self):
        target=self.root/"Pictures"/"Steam Screenshots"
        def screenshot(user,env,path):
            self.assertTrue(target.is_dir())
            return self.image
        with patch.object(sc,"session_user",return_value=self.user),patch.object(sc,"screen_environment",return_value={"XDG_RUNTIME_DIR":str(self.root)}),patch.object(sc,"wayland_capture",side_effect=screenshot),patch.object(sc,"system_bin") as system:
            r=sc.capture(target)
        self.assertTrue(r["ok"])
        self.assertEqual(r["method"],"Gamescope Wayland")
        self.assertEqual(Path(r["path"]).read_bytes(),png())
        system.assert_not_called()
    def test_kde_steam_environment(self):
        proc=self.root/"proc";proc.mkdir()
        runtime=self.root/"runtime";runtime.mkdir()
        auth=self.root/"xauth";auth.write_text("test")
        def fake_proc(pid,comm,env):
            q=proc/str(pid);q.mkdir()
            (q/"comm").write_text(comm+"\n")
            (q/"exe").symlink_to("/usr/bin/"+comm)
            (q/"environ").write_bytes(b"\0".join((k+"="+v).encode() for k,v in env.items()))
        fake_proc(42,"steam",{"XDG_CURRENT_DESKTOP":"KDE","DISPLAY":":1","XDG_SESSION_TYPE":"x11","XDG_RUNTIME_DIR":str(runtime),"PRIVATE_KEY":"secret"})
        fake_proc(43,"kwin_x11",{"DISPLAY":":1","XAUTHORITY":str(auth),"XDG_RUNTIME_DIR":str(runtime)})
        steam,kde=sc.session_coordinates(self.user,proc)
        self.assertEqual(steam["_SAS_SESSION"],"desktop")
        self.assertEqual(steam["DISPLAY"],":1")
        self.assertEqual(steam["XAUTHORITY"],str(auth))
        self.assertNotIn("PRIVATE_KEY",steam)
        self.assertEqual(sc.select_desktop(steam,None),steam)
        (proc/"42/environ").write_bytes(b"DISPLAY=:0\0GAMESCOPE_WAYLAND_DISPLAY=gamescope-2")
        steam,kde=sc.session_coordinates(self.user,proc)
        self.assertEqual(steam["_SAS_SESSION"],"gamescope")
        self.assertIsNone(sc.select_desktop(steam,None))
    def test_desktop_candidate_only_without_gamescope(self):
        env={"_SAS_DESKTOP_CANDIDATE":json.dumps({"_SAS_SESSION":"desktop","DISPLAY":":1","XDG_RUNTIME_DIR":str(self.root),"XDG_SESSION_TYPE":"x11"}),"GAMESCOPE_WAYLAND_DISPLAY":"gamescope-0","WAYLAND_DISPLAY":"gamescope-0"}
        self.assertIsNone(sc.select_desktop(env,42))
        desktop=sc.select_desktop(env,None)
        self.assertEqual(desktop["DISPLAY"],":1")
        self.assertNotIn("GAMESCOPE_WAYLAND_DISPLAY",desktop)
        self.assertNotIn("WAYLAND_DISPLAY",desktop)
    def test_spectacle_instant_capture_without_notification(self):
        env={"_SAS_SESSION":"desktop","DISPLAY":":1","XDG_SESSION_TYPE":"x11","XDG_RUNTIME_DIR":str(self.root)}
        def fake(args,user,env,timeout):
            self.assertEqual(args[1:-1],["--background","--nonotify","--fullscreen","--delay","0","--output"])
            self.assertEqual(env["DISPLAY"],":1")
            self.assertEqual(env["QT_QPA_PLATFORM"],"xcb")
            self.assertNotIn("_SAS_SESSION",env)
            Path(args[-1]).write_bytes(png())
            return SimpleNamespace(returncode=0)
        with patch.object(sc,"session_user",return_value=self.user),patch.object(sc,"screen_environment",return_value=env),patch.object(sc,"system_bin",return_value="/usr/bin/spectacle"),patch.object(sc,"run_session",side_effect=fake),patch.object(sc,"active_gamescope_pid") as pid,patch.object(sc,"wayland_capture") as wayland:
            r=sc.capture(self.root/"Screenshots")
        self.assertTrue(r["ok"])
        self.assertEqual(r["method"],"KDE Spectacle")
        self.assertEqual(Path(r["path"]).read_bytes(),png())
        pid.assert_not_called()
        wayland.assert_not_called()
    def test_desktop_ffmpeg_fallback_single_frame_and_no_wayland(self):
        def fake(args,user,env,timeout):
            self.assertIn("x11grab",args)
            self.assertIn(":1",args)
            self.assertEqual(args[args.index("-frames:v")+1],"1")
            Path(args[-1]).write_bytes(png())
            return SimpleNamespace(returncode=0)
        with patch.object(sc,"spectacle_capture",side_effect=OSError("test failure")),patch.object(sc,"system_bin",return_value="/usr/bin/ffmpeg"),patch.object(sc,"run_session",side_effect=fake) as run:
            self.assertEqual(sc.desktop_capture(self.user,{"XDG_SESSION_TYPE":"x11","DISPLAY":":1"},self.root),(self.image,"KDE X11"))
            with self.assertRaises(OSError):sc.desktop_capture(self.user,{"XDG_SESSION_TYPE":"wayland","DISPLAY":":1"},self.root)
            self.assertEqual(run.call_count,1)
    def test_signal_guard(self):
        with patch.object(sc,"validated_gamescope",return_value=True),patch.object(sc.os,"pidfd_open",return_value=123),patch.object(sc.os,"close") as close,patch.object(sc.signal,"pidfd_send_signal") as send,patch.object(Path,"read_text",return_value=f"SigCgt: {1<<(signal.SIGUSR2-1):016x}"):
            sc.send_screenshot_signal(42,self.user)
            send.assert_called_once_with(123,signal.SIGUSR2)
            close.assert_called_once_with(123)
        with patch.object(sc,"validated_gamescope",return_value=True),patch.object(sc.os,"pidfd_open",return_value=123),patch.object(sc.os,"close"),patch.object(sc.signal,"pidfd_send_signal") as send,patch.object(Path,"read_text",return_value="SigCgt: 0000000000000000"):
            with self.assertRaises(OSError):sc.send_screenshot_signal(42,self.user)
            send.assert_not_called()
        with patch.object(sc,"validated_gamescope",return_value=False),patch.object(sc.os,"pidfd_open") as open_fd:
            with self.assertRaises(OSError):sc.send_screenshot_signal(42,self.user)
            open_fd.assert_not_called()
    def test_namespace_png_alias_and_old_files(self):
        folder=self.root/"tmp";folder.mkdir()
        alias=self.root/"alias";alias.symlink_to(folder,target_is_directory=True)
        old=folder/"gamescope.png";old.write_bytes(png())
        before=sc.snapshot_pngs([folder,alias])
        self.assertIsNone(sc.wait_fresh_png([folder,alias],before,self.user.pw_uid,.01))
        new=folder/"gamescope_2026-12-26_04-17-52.png";new.write_bytes(png())
        self.assertEqual(sc.wait_fresh_png([folder,alias],before,self.user.pw_uid,.2),self.image)
        (folder/"gamescope_2026-12-26_04-17-53.png").write_bytes(png())
        with self.assertRaises(OSError):sc.wait_fresh_png([folder,alias],before,self.user.pw_uid,.2)
    def test_signal_capture_after_wayland_failure(self):
        with patch.object(sc,"session_user",return_value=self.user),patch.object(sc,"screen_environment",return_value={"XDG_RUNTIME_DIR":str(self.root)}),patch.object(sc,"active_gamescope_pid",return_value=42),patch.object(sc,"wayland_capture",side_effect=OSError("Connection refused")),patch.object(sc,"signal_capture",return_value=self.image) as fallback,patch.object(sc,"system_bin") as system:
            r=sc.capture(self.root/"Screenshots")
        self.assertTrue(r["ok"])
        self.assertEqual(r["method"],"Gamescope SIGUSR2")
        self.assertEqual(fallback.call_args.args[1]["_SAS_GAMESCOPE_PID"],"42")
        system.assert_not_called()
    def test_pipewire_node_choice(self):
        def node(name,serial,pid,media="Video/Source"):
            return {"type":"PipeWire:Interface:Node","info":{"props":{"node.name":name,"object.serial":serial,"application.process.id":pid,"media.class":media}}}
        other=node("webcam",12,42)
        good=node("gamescope",34,42)
        other_gs=node("gamescope",56,99)
        self.assertEqual(sc.pipewire_node([other,good],42),"34")
        self.assertIsNone(sc.pipewire_node([other]))
        self.assertIsNone(sc.pipewire_node([good,other_gs]))
        self.assertEqual(sc.pipewire_node([good,other_gs],42),"34")
        self.assertIsNone(sc.pipewire_node([node("gamescope",10,42,"Audio/Source")]))
        clients=[{"id":11,"type":"PipeWire:Interface:Client","info":{"props":{"application.process.id":42}}}]
        owner=good["info"]["props"];owner.pop("application.process.id");owner["client.id"]=11
        self.assertEqual(sc.pipewire_node([*clients,good,other_gs],42),"34")
    def test_pipewire_single_frame(self):
        dump=[{"type":"PipeWire:Interface:Node","info":{"props":{"node.name":"gamescope","media.class":"Video/Source","object.serial":34}}}]
        def run(args,user,env,timeout):
            if args[0].endswith("pw-dump"):
                return SimpleNamespace(returncode=0,stdout=json.dumps(dump))
            self.assertIn("num-buffers=1",args)
            self.assertIn("target-object=34",args)
            self.assertIn("snapshot=true",args)
            Path(next(x[9:] for x in args if x.startswith("location="))).write_bytes(png())
            return SimpleNamespace(returncode=0,stdout="")
        with patch.object(sc,"system_bin",side_effect=lambda name:"/usr/bin/"+name),patch.object(sc,"run_session",side_effect=run):
            self.assertEqual(sc.pipewire_capture(self.user,{},self.root/"test.png"),self.image)
    def test_compositor_identity_and_socket_discovery(self):
        proc=self.root/"proc";proc.mkdir()
        p=proc/"42";p.mkdir()
        (p/"comm").write_text("gamescope-wl\n")
        (p/"exe").symlink_to("/usr/bin/gamescope")
        (p/"fd").mkdir()
        (p/"fd/7").symlink_to("socket:[9876]")
        (p/"net").mkdir()
        path=self.root/"gamescope-8"
        (p/"net/unix").write_text("Num RefCount Protocol Flags Type St Inode Path\n000: 00000002 00000000 00010000 0001 01 9876 "+str(path)+"\n000: 00000002 00000000 00010000 0001 01 1111 "+str(self.root/"gamescope-9")+"\n")
        # No real sockets in the test sandbox; simulate socket metadata.
        sock_stat=SimpleNamespace(st_mode=0o140755,st_uid=self.user.pw_uid)
        with patch.object(Path,"lstat",return_value=sock_stat):
            self.assertEqual(sc.compositor_listeners(42,self.user,proc),[p/"root"/str(path).lstrip("/"),path])
        self.assertTrue(sc.validated_gamescope(42,self.user,proc))
        self.assertEqual(sc.gamescope_pids(self.user,proc),[42])
        (p/"exe").unlink()
        (p/"exe").symlink_to("/usr/bin/other")
        self.assertFalse(sc.validated_gamescope(42,self.user,proc))
        self.assertEqual(sc.gamescope_pids(self.user,proc),[])
    def test_folder_failure_stops_capture_and_is_clear(self):
        target=self.root/"not-a-directory";target.write_text("test")
        with patch.object(sc,"wayland_capture") as capture:
            r=sc.capture(target)
        capture.assert_not_called()
        self.assertFalse(r["ok"])
        self.assertIn("Папка скриншотов",r["error"])
    def test_gamescope_command(self):
        def fake(args,user,env,timeout=3):
            self.assertEqual(args[1],"screenshot")
            self.assertEqual(args[3],"3")
            Path(args[2]).write_bytes(png())
            return SimpleNamespace(returncode=0)
        with patch.object(sc,"active_gamescope_pid",return_value=None),patch.object(sc,"session_user",return_value=self.user),patch.object(sc,"screen_environment",return_value={"XDG_RUNTIME_DIR":str(self.root)}),patch.object(sc,"system_bin",return_value="/usr/bin/gamescopectl"),patch.object(sc,"run_session",side_effect=fake),patch.object(sc,"wayland_capture",side_effect=OSError("test unavailable")):
            r=sc.capture(self.root/"Screenshots")
        self.assertTrue(r["ok"])
        self.assertEqual(r["method"],"gamescopectl")
        self.assertEqual((r["width"],r["height"]),(2,3))
        self.assertEqual(Path(r["path"]).read_bytes(),png())
    def test_code_one_explains_stderr(self):
        with patch.object(sc,"session_user",return_value=self.user),patch.object(sc,"screen_environment",return_value={"XDG_RUNTIME_DIR":str(self.root)}),patch.object(sc,"wayland_capture",side_effect=OSError("no socket")),patch.object(sc,"system_bin",return_value="/usr/bin/gamescopectl"),patch.object(sc,"run_session",return_value=SimpleNamespace(returncode=1,stderr="Failed to connect to gamescope",stdout="")),patch.object(sc,"xprop_capture",side_effect=OSError("X11:no PNG")):
            r=sc.capture(self.root/"Screenshots")
        self.assertFalse(r["ok"])
        self.assertIn("Failed to connect to gamescope",r["error"])
        self.assertIn("no socket",r["error"])
        self.assertIn("X11:no PNG",r["error"])
    def test_fallback_and_failure(self):
        with patch.object(sc,"session_user",return_value=self.user),patch.object(sc,"screen_environment",return_value={}),patch.object(sc,"system_bin",return_value=None),patch.object(sc,"xprop_capture",return_value=self.image),patch.object(sc,"wayland_capture",side_effect=OSError("test unavailable")):
            r=sc.capture(self.root/"fallback")
            self.assertTrue(r["ok"])
            self.assertEqual(r["method"],"Gamescope X11")
        with patch.object(sc,"system_bin",return_value=None),patch.object(sc,"xprop_capture",side_effect=OSError("test failure")),patch.object(sc,"wayland_capture",side_effect=OSError("test unavailable")):
            r=sc.capture(self.root/"failure")
            self.assertFalse(r["ok"])
            self.assertIn("test failure",r["error"])
            self.assertTrue((self.root/"failure").is_dir())
            self.assertEqual(list((self.root/"failure").iterdir()),[])

if __name__=="__main__":unittest.main()
