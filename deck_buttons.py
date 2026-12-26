"""Read-only Steam Deck built-in controller hotkey.

Only USB 28de:1205 reports of type 0x09 are accepted. No grabs,
key injection, feature reports, raw packet logging, or keyboard monitoring.
Button offsets from Linux hid-steam.c and SDL SteamDeckButtons.
"""
import asyncio
import os
import re
import time
from pathlib import Path

CHOICES = {"triple_l5", "double_l5", "steam_r4", "rear", "sticks", "off"}
SCREEN_CHOICES = {"triple_r5", "double_r5", "steam_l4", "screen", "off"}
HID_ID = "HID_ID=0003:000028DE:00001205"


def decode(data, choice):
    # Some HID interfaces prefix a zero report ID.
    if len(data) == 65 and data[0] == 0 and data[3] == 9:
        data = data[1:]
    if len(data) < 16 or data[2] != 0x09:
        return None
    if choice in ("triple_l5","double_l5"):
        return bool(data[9] & 0x80), False
    if choice in ("triple_r5","double_r5"):
        return bool(data[10] & 0x01), False
    if choice == "rear":
        # Lower rear grips: L5 at byte 9 bit 7, R5 at byte 10 bit 0.
        return bool(data[9] & 0x80), bool(data[10] & 0x01)
    if choice in ("steam_l4", "steam_r4"):
        # Low button word bit 13 = STEAM, high word bits 9/10 = L4/R4.
        return bool(data[9] & 0x20), bool(data[13] & (0x02 if choice == "steam_l4" else 0x04))
    if choice == "screen":
        # Upper rear grips: SteamDeck ulButtonsH bit 9 (L4), bit 10 (R4).
        return bool(data[13] & 0x02), bool(data[13] & 0x04)
    if choice == "sticks":
        return bool(data[10] & 0x40), bool(data[11] & 0x04)
    return False, False


def list_nodes(root=Path("/sys/class/hidraw"), dev=Path("/dev")):
    found = []
    try:
        children = sorted(root.iterdir())
    except OSError:
        return found
    for node in children:
        if not re.fullmatch(r"hidraw\d+", node.name):
            continue
        try:
            device = node / "device"
            ids = (device / "uevent").read_text(errors="replace").upper().splitlines()
            if HID_ID not in ids:
                continue
            resolved = device.resolve()
            # Skip boot keyboard and mouse interfaces on the same USB device.
            for parent in (resolved, *resolved.parents):
                protocol = parent / "bInterfaceProtocol"
                if protocol.is_file():
                    if protocol.read_text().strip() in ("01", "02", "1", "2"):
                        break
                    found.append(str(dev / node.name))
                    break
            else:
                found.append(str(dev / node.name))
        except OSError:
            continue
    return found


class Chord:
    def __init__(self, hold=0.45):
        self.hold=hold
        self.armed=False
        self.since=None
        self.fired=False
        self.left=False
        self.right=False

    def block(self):
        # Require a full release before a legacy chord can fire again.
        self.armed=False
        self.since=None

    def feed(self, left, right, now):
        self.left, self.right = left, right
        if not left and not right:
            self.armed=True
            self.since=None
            self.fired=False
            return False
        if not self.armed or self.fired:
            return False
        if not (left and right):
            self.since=None
            return False
        if self.since is None:
            self.since=now
        if now-self.since>=self.hold:
            self.fired=True
            return True
        return False


class SteamChordPair:
    """One action per STEAM gesture; no repeat or ambiguous three-button chord."""
    def __init__(self, hold=0.12):
        self.hold=hold
        self.armed=False
        self.pending=None
        self.since=0.0

    def feed(self, steam, l4, r4, now, art_enabled, screen_enabled):
        if not (steam or l4 or r4):
            self.armed=True
            self.pending=None
            return None
        if not self.armed:
            return None
        if steam and l4 and r4:
            self.armed=False
            self.pending=None
            return None
        action=None
        if steam and r4 and art_enabled:
            action="artwork"
        elif steam and l4 and screen_enabled:
            action="screen"
        if action is None:
            self.pending=None
            return None
        if action!=self.pending:
            self.pending=action
            self.since=now
            return None
        if now-self.since>=self.hold:
            self.armed=False
            self.pending=None
            return action
        return None


class TapSequence:
    """Complete rapid taps. Once a burst fires, ignore extra taps until a
    quiet interval. Long holds, slow sequences and overlapping grips reset."""
    def __init__(self, taps=3, max_hold=0.35, max_gap=0.40, min_hold=0.015, min_gap=0.025):
        self.taps=taps
        self.max_hold=max_hold
        self.max_gap=max_gap
        self.min_hold=min_hold
        self.min_gap=min_gap
        self.reset()

    def reset(self):
        self.armed=False
        self.down_since=None
        self.last_up=None
        self.count=0
        self.consumed=False

    def feed(self, pressed, now, blocked=False):
        if blocked:
            self.reset()
            return False
        if not self.armed:
            if not pressed:
                self.armed=True
            return False
        if pressed:
            if self.down_since is None:
                if self.last_up is None or now-self.last_up>self.max_gap:
                    self.count=0
                    self.consumed=False
                elif now-self.last_up<self.min_gap:
                    # Reject contact bounce as a distinct click.
                    self.count=0
                    self.consumed=True
                self.down_since=now
            elif now-self.down_since>self.max_hold:
                self.reset()
            return False
        if self.down_since is None:
            return False
        duration=now-self.down_since
        self.down_since=None
        self.last_up=now
        if not self.min_hold<=duration<=self.max_hold:
            self.count=0
            self.consumed=True
            return False
        if self.consumed:
            return False
        self.count+=1
        if self.count==self.taps:
            self.count=0
            self.consumed=True
            return True
        return False


class DeckReader:
    def __init__(self, emit):
        self.emit=emit
        self.choice="off"
        self.screen_choice="off"
        self.screen_seq=0
        self.screen_last_fire=0.0
        self.screen_left=self.screen_right=False
        self.nodes={}
        self.scan_task=None
        self.loop=None
        self.seq=0
        self.last_fire=0.0
        self.last_report=0.0
        self.reports=0
        self.error=""
        self.left=False
        self.right=False

    @property
    def screen_enabled(self):
        return self.screen_choice!="off"

    async def configure(self, choice, screen_choice="off"):
        # Accept the previous boolean RPC for backward compatibility.
        if isinstance(screen_choice,bool):
            screen_choice="screen" if screen_choice else "off"
        if screen_choice not in SCREEN_CHOICES:
            raise ValueError("Неизвестная комбинация скриншотов")
        if choice not in CHOICES:
            raise ValueError("Неизвестная комбинация")
        if choice == self.choice and screen_choice==self.screen_choice and self.scan_task and not self.scan_task.done():
            return self.status()
        await self.stop()
        self.choice=choice
        self.screen_choice=screen_choice
        self.left=self.right=self.screen_left=self.screen_right=False
        self.last_report=0.0
        self.reports=0
        self.error=""
        if choice != "off" or self.screen_enabled:
            self.loop=asyncio.get_running_loop()
            self.rescan()
            self.scan_task=asyncio.create_task(self.scan_loop())
        return self.status()

    async def scan_loop(self):
        try:
            while self.choice!="off" or self.screen_enabled:
                await asyncio.sleep(3)
                self.rescan()
        except asyncio.CancelledError:
            pass

    def rescan(self):
        paths=set(list_nodes())
        for fd, info in list(self.nodes.items()):
            if info[0] not in paths:
                self.drop(fd)
        errors=[]
        self.error=""
        for path in sorted(paths-{info[0] for info in self.nodes.values()}):
            fd=None
            try:
                fd=os.open(path, os.O_RDONLY|os.O_NONBLOCK|os.O_CLOEXEC)
                self.nodes[fd]=(path, Chord(), Chord(hold=0.55), SteamChordPair(),
                                TapSequence(3 if self.choice=="triple_l5" else 2),
                                TapSequence(3 if self.screen_choice=="triple_r5" else 2))
                self.loop.add_reader(fd, self.read, fd)
            except OSError as e:
                if fd is not None:
                    self.drop(fd)
                errors.append(f"{Path(path).name}: {e.strerror or str(e)}")
            except Exception as e:
                if fd is not None:
                    self.drop(fd)
                errors.append(str(e))
        if not self.nodes:
            self.error="; ".join(errors) or "Встроенный USB-контроллер Steam Deck не найден"

    def read(self, fd):
        info=self.nodes.get(fd)
        if not info or (self.choice=="off" and not self.screen_enabled):
            return
        tracker, screen_tracker, steam_tracker, l5_tap, r5_tap=info[1:]
        for _ in range(32):
            try:
                data=os.read(fd,256)
            except BlockingIOError:
                return
            except OSError:
                self.drop(fd)
                return
            if not data:
                self.drop(fd)
                return
            state=decode(data,self.choice)
            if state is None:
                continue
            now=time.monotonic()
            self.last_report=now
            self.reports+=1
            self.left,self.right=state
            screen=decode(data,self.screen_choice)
            self.screen_left,self.screen_right=screen
            steam,l4=decode(data,"steam_l4")
            _,r4=decode(data,"steam_r4")
            steam_mode=self.choice=="steam_r4" or self.screen_choice=="steam_l4"
            # Shared modifier uses a single state machine; ambiguous three-
            # button presses and switching paddles mid-hold cannot fire twice.
            action=steam_tracker.feed(steam,l4,r4,now,
                                      self.choice=="steam_r4",self.screen_choice=="steam_l4")
            fire_art=action=="artwork"
            fire_screen=action=="screen"
            # Physical lower grips: each must be tapped the configured number of times.
            # Ignore a gesture when STEAM or the other lower grip is held,
            # including mixed configurations using the legacy L5+R5 chord.
            l5,r5=decode(data,"rear")
            if self.choice in ("triple_l5","double_l5"):
                fire_art=l5_tap.feed(l5,now,blocked=steam or r5)
            if self.screen_choice in ("triple_r5","double_r5"):
                fire_screen=r5_tap.feed(r5,now,blocked=steam or l5)
            if self.choice in ("rear","sticks"):
                if steam_mode and steam:
                    tracker.block()
                else:
                    fire_art=tracker.feed(*state,now)
            if self.screen_choice=="screen":
                if steam_mode and steam:
                    screen_tracker.block()
                else:
                    fire_screen=screen_tracker.feed(*screen,now)
            if fire_art and now-self.last_fire>1.0:
                self.seq+=1
                self.last_fire=now
                asyncio.create_task(self.notify(self.seq,self.choice))
            if fire_screen and now-self.screen_last_fire>1.0:
                if all(state) and self.choice!="off":
                    continue
                self.screen_seq+=1
                self.screen_last_fire=now
                asyncio.create_task(self.notify(self.screen_seq,"screen"))

    async def notify(self, seq, choice):
        try:
            await self.emit(seq,choice)
        except Exception:
            # Frontend polls the sequence counter too, so no event is lost.
            pass

    def drop(self, fd):
        self.nodes.pop(fd,None)
        try:
            if self.loop:
                self.loop.remove_reader(fd)
        except Exception:
            pass
        try:
            os.close(fd)
        except OSError:
            pass

    async def stop(self):
        self.choice="off"
        self.screen_choice="off"
        if self.scan_task:
            self.scan_task.cancel()
            try:
                await self.scan_task
            except asyncio.CancelledError:
                pass
            self.scan_task=None
        for fd in list(self.nodes):
            self.drop(fd)
        self.left=self.right=self.screen_left=self.screen_right=False
        self.last_report=0.0

    def status(self):
        now=time.monotonic()
        awake=bool(self.last_report and now-self.last_report<3)
        return {"choice":self.choice,"active":awake,"nodes":len(self.nodes),
                "reports":self.reports,"left":self.left if awake else False,
                "right":self.right if awake else False,
                "seq":self.seq,"age_ms":int((now-self.last_fire)*1000) if self.last_fire else None,
                "error":self.error,"screen_enabled":self.screen_enabled,"screen_choice":self.screen_choice,"screen_seq":self.screen_seq,
                "screen_left":self.screen_left if awake else False,"screen_right":self.screen_right if awake else False}
