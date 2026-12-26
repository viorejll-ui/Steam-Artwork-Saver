import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from deck_buttons import Chord, DeckReader, SteamChordPair, TapSequence, decode, list_nodes


def report(l5=False,r5=False,l3=False,r3=False,typ=9,l4=False,r4=False,steam=False):
    data=bytearray(64)
    data[0]=1;data[2]=typ
    if steam:data[9]|=0x20
    if l5:data[9]|=0x80
    if r5:data[10]|=0x01
    if l3:data[10]|=0x40
    if r3:data[11]|=0x04
    if l4:data[13]|=0x02
    if r4:data[13]|=0x04
    return bytes(data)


class Tests(unittest.TestCase):
    def test_exact_buttons(self):
        self.assertEqual(decode(report(l5=True),"rear"),(True,False))
        self.assertEqual(decode(report(r5=True),"rear"),(False,True))
        self.assertEqual(decode(report(l5=True,r5=True),"rear"),(True,True))
        self.assertEqual(decode(report(l3=True,r3=True),"rear"),(False,False))
        self.assertEqual(decode(report(l3=True,r3=True),"sticks"),(True,True))
        self.assertEqual(decode(b"\x00"+report(l5=True,r5=True),"rear"),(True,True))
        self.assertIsNone(decode(report(typ=4),"rear"))
        self.assertIsNone(decode(b"abc","rear"))
    def test_upper_rear_grips(self):
        self.assertEqual(decode(report(l4=True),"screen"),(True,False))
        self.assertEqual(decode(report(r4=True),"screen"),(False,True))
        self.assertEqual(decode(report(l4=True,r4=True),"screen"),(True,True))
        self.assertEqual(decode(report(l4=True,r4=True),"rear"),(False,False))
        self.assertEqual(decode(report(l5=True,r5=True),"screen"),(False,False))
    def test_steam_button_bits(self):
        for mode,grip in (("steam_r4","r4"),("steam_l4","l4")):
            self.assertEqual(decode(report(steam=True),mode),(True,False))
            self.assertEqual(decode(report(**{grip:True}),mode),(False,True))
            self.assertEqual(decode(report(steam=True,**{grip:True}),mode),(True,True))
            self.assertEqual(decode(b"\x00"+report(steam=True,**{grip:True}),mode),(True,True))
            self.assertEqual(decode(report(l5=True,r5=True),mode),(False,False))
        self.assertEqual(decode(report(steam=True,l4=True),"steam_r4"),(True,False))
        self.assertEqual(decode(report(steam=True,r4=True),"steam_l4"),(True,False))

    def test_steam_pair_once_and_ambiguous_press(self):
        c=SteamChordPair()
        def feed(t,steam=False,l4=False,r4=False,art=True,screen=True):
            return c.feed(steam,l4,r4,t,art,screen)
        self.assertIsNone(feed(0,True,True)) # held at startup
        self.assertIsNone(feed(.5,True,True))
        feed(1)
        self.assertIsNone(feed(2,True,True,True))
        self.assertIsNone(feed(2.5,True,True)) # ambiguous gesture blocked until full release
        feed(3)
        self.assertIsNone(feed(4,True))
        self.assertIsNone(feed(4.1,True,True))
        self.assertEqual(feed(4.3,True,True),"screen")
        self.assertIsNone(feed(5,True,True))
        self.assertIsNone(feed(5.1,True,False,True))
        self.assertIsNone(feed(5.4,True,False,True)) # no second action with same STEAM hold
        feed(6)
        self.assertIsNone(feed(7,True,False,True))
        self.assertEqual(feed(7.2,True,False,True),"artwork")
        feed(8)
        self.assertIsNone(feed(9,True,True,screen=False))
        self.assertIsNone(feed(9.2,True,True,screen=False))
        feed(10)
        self.assertIsNone(feed(11,True,False,True,art=False))
        self.assertIsNone(feed(11.2,True,False,True,art=False))

    def test_triple_physical_grip_bits(self):
        for count in ("triple","double"):
            self.assertEqual(decode(report(l5=True),count+"_l5"),(True,False))
            self.assertEqual(decode(report(r5=True),count+"_r5"),(True,False))
            self.assertEqual(decode(report(r5=True),count+"_l5"),(False,False))
            self.assertEqual(decode(report(l5=True),count+"_r5"),(False,False))
            self.assertEqual(decode(report(steam=True,l4=True,r4=True),count+"_l5"),(False,False))
    def test_triple_taps_no_early_or_extra_event(self):
        c=TapSequence(3)
        c.feed(False,0)
        def tap(t):
            self.assertFalse(c.feed(True,t))
            return c.feed(False,t+.08)
        self.assertFalse(tap(1))
        self.assertFalse(tap(1.2))
        self.assertTrue(tap(1.4))
        for t in (1.6,1.8,2.0,2.2):
            self.assertFalse(tap(t)) # one notification for one burst
        self.assertFalse(tap(3))
        self.assertFalse(tap(3.2))
        self.assertTrue(tap(3.4))
    def test_tap_sequence_reject_slow_hold_overlap_and_bounce(self):
        c=TapSequence(3)
        def tap(t):
            self.assertFalse(c.feed(True,t))
            return c.feed(False,t+.08)
        self.assertFalse(c.feed(True,0)) # held as plugin starts
        self.assertFalse(c.feed(False,.1))
        self.assertFalse(tap(1))
        self.assertFalse(tap(2)) # slow gap resets count
        self.assertFalse(tap(2.2))
        c.feed(True,2.4);self.assertFalse(c.feed(True,2.9))
        self.assertFalse(c.feed(False,3.0))
        self.assertFalse(tap(4));self.assertFalse(tap(4.2))
        self.assertFalse(c.feed(True,4.4,blocked=True))
        self.assertFalse(c.feed(False,4.5))
        self.assertFalse(tap(4.7));self.assertFalse(tap(4.9))
        c.feed(True,5.1);self.assertFalse(c.feed(False,5.101)) # bounce
        self.assertFalse(tap(5.3))
        self.assertFalse(tap(6))
        self.assertFalse(tap(6.2))
        self.assertTrue(tap(6.4))
    def test_optional_double_tap(self):
        c=TapSequence(2);c.feed(False,0)
        c.feed(True,1);self.assertFalse(c.feed(False,1.08))
        c.feed(True,1.2);self.assertTrue(c.feed(False,1.28))
        c.feed(True,1.4);self.assertFalse(c.feed(False,1.48))

    def test_hold_once_and_release(self):
        c=Chord()
        self.assertFalse(c.feed(True,True,0.0)) # held before plugin starts
        self.assertFalse(c.feed(True,True,1.0))
        c.feed(False,False,2)
        c.feed(True,False,3);c.feed(True,True,3.2)
        self.assertFalse(c.feed(True,True,3.4))
        self.assertTrue(c.feed(True,True,3.7))
        self.assertFalse(c.feed(True,True,4))
        c.feed(True,False,4.1);c.feed(True,True,4.2)
        self.assertFalse(c.feed(True,True,5))
        c.feed(False,False,5.1)
        c.feed(True,True,5.2)
        self.assertTrue(c.feed(True,True,5.7))
    def test_short_hold(self):
        c=Chord();c.feed(False,False,0)
        c.feed(True,True,0.2);c.feed(True,False,0.3)
        c.feed(True,True,0.4)
        self.assertFalse(c.feed(True,True,0.5))
    def test_device_filter(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"sys";root.mkdir();dev=Path(d)/"dev"
            def node(n,ident,protocol):
                p=root/n/"device";p.mkdir(parents=True)
                (p/"uevent").write_text("DRIVER=steam\nHID_ID="+ident+"\n")
                (p/"bInterfaceProtocol").write_text(protocol)
            node("hidraw1","0003:000028DE:00001205","00")
            node("hidraw2","0003:000028DE:00001205","01")
            node("hidraw3","0003:00001234:00001205","00")
            node("hidraw4","0003:000028DE:00001205","02")
            self.assertEqual(list_nodes(root,dev),[str(dev/"hidraw1")])


class Integration(unittest.IsolatedAsyncioTestCase):
    async def test_real_event_loop_reader_with_synthetic_reports(self):
        fired=[]
        async def emit(seq,choice):fired.append((seq,choice))
        reader=DeckReader(emit)
        # Simulated device FD, actual async reader + chord logic.
        r,w=os.pipe2(os.O_NONBLOCK|os.O_CLOEXEC)
        try:
            with patch("deck_buttons.list_nodes",return_value=["/dev/hidraw77"]),patch("deck_buttons.os.open",return_value=r):
                await reader.configure("rear")
            os.write(w,report());await asyncio.sleep(.035)
            os.write(w,report(l5=True,r5=True));await asyncio.sleep(.49)
            os.write(w,report(l5=True,r5=True));await asyncio.sleep(.04)
            self.assertEqual(fired,[(1,"rear")])
            self.assertTrue(reader.status()["active"])
            self.assertEqual(reader.status()["seq"],1)
            os.write(w,report(l5=True,r5=True));await asyncio.sleep(.04)
            self.assertEqual(len(fired),1)
            os.write(w,report());await asyncio.sleep(.04)
            self.assertFalse(reader.status()["left"])
            self.assertFalse(reader.status()["right"])
        finally:
            await reader.stop()
            os.close(w)
        self.assertEqual(reader.status()["nodes"],0)

    async def test_independent_screenshot_shortcut(self):
        for choice in ("rear","off"):
            fired=[]
            async def emit(seq,choice):fired.append((seq,choice))
            reader=DeckReader(emit)
            r,w=os.pipe2(os.O_NONBLOCK|os.O_CLOEXEC)
            try:
                with patch("deck_buttons.list_nodes",return_value=["/dev/hidraw77"]),patch("deck_buttons.os.open",return_value=r):
                    await reader.configure(choice,True)
                os.write(w,report());await asyncio.sleep(.035)
                os.write(w,report(l4=True,r4=True));await asyncio.sleep(.58)
                os.write(w,report(l4=True,r4=True));await asyncio.sleep(.04)
                self.assertEqual(fired,[(1,"screen")])
                os.write(w,report(l4=True,r4=True));await asyncio.sleep(.04)
                self.assertEqual(fired,[(1,"screen")])
                self.assertEqual(reader.status()["screen_seq"],1)
                self.assertEqual(reader.status()["seq"],0)
                os.write(w,report());await asyncio.sleep(.03)
                os.write(w,report(l5=True,r5=True));await asyncio.sleep(.49)
                os.write(w,report(l5=True,r5=True));await asyncio.sleep(.04)
                self.assertEqual(fired,[(1,"screen"),(1,"rear")] if choice=="rear" else [(1,"screen")])
            finally:
                await reader.stop()
                os.close(w)

    async def test_real_reader_steam_shortcuts(self):
        fired=[]
        async def emit(seq,choice):fired.append((seq,choice))
        reader=DeckReader(emit)
        r,w=os.pipe2(os.O_NONBLOCK|os.O_CLOEXEC)
        async def send(**buttons):
            os.write(w,report(**buttons))
            await asyncio.sleep(.025)
        async def hold(**buttons):
            await send(**buttons);await asyncio.sleep(.14);await send(**buttons)
        try:
            with patch("deck_buttons.list_nodes",return_value=["/dev/hidraw77"]),patch("deck_buttons.os.open",return_value=r):
                await reader.configure("steam_r4","steam_l4")
            await send()
            await hold(steam=True,l4=True,r4=True)
            await hold(steam=True,l4=True)
            self.assertEqual(fired,[])
            await send()
            await hold(l4=True,r4=True) # previous modes disabled
            await send()
            await hold(l5=True,r5=True)
            await send()
            await hold(steam=True)
            await hold(steam=True,r4=True)
            self.assertEqual(fired,[(1,"steam_r4")])
            await hold(steam=True,l4=True)
            self.assertEqual(fired,[(1,"steam_r4")])
            await send()
            await hold(steam=True,l4=True)
            await hold(steam=True,l4=True)
            self.assertEqual(fired,[(1,"steam_r4"),(1,"screen")])
            self.assertEqual(reader.status()["screen_choice"],"steam_l4")
            self.assertEqual(reader.status()["screen_seq"],1)
            self.assertEqual(reader.status()["seq"],1)
        finally:
            await reader.stop()
            os.close(w)

    async def test_real_reader_triple_lower_grips(self):
        fired=[]
        async def emit(seq,choice):fired.append((seq,choice))
        reader=DeckReader(emit)
        r,w=os.pipe2(os.O_NONBLOCK|os.O_CLOEXEC)
        async def send(**buttons):
            os.write(w,report(**buttons))
            await asyncio.sleep(.065)
        async def tap(**buttons):
            await send(**buttons);await send()
        try:
            with patch("deck_buttons.list_nodes",return_value=["/dev/hidraw77"]),patch("deck_buttons.os.open",return_value=r):
                await reader.configure("triple_l5","triple_r5")
            await send()
            for _ in range(3):await tap(l5=True,r5=True)
            for _ in range(3):await tap(steam=True,r4=True)
            for _ in range(3):await tap(l4=True,r4=True)
            self.assertEqual(fired,[])
            await tap(l5=True);await tap(l5=True)
            self.assertEqual(fired,[])
            await tap(l5=True)
            self.assertEqual(fired,[(1,"triple_l5")])
            await tap(l5=True);await tap(l5=True);await tap(l5=True)
            self.assertEqual(fired,[(1,"triple_l5")])
            await tap(r5=True);await tap(r5=True)
            self.assertEqual(fired,[(1,"triple_l5")])
            await tap(r5=True)
            self.assertEqual(fired,[(1,"triple_l5"),(1,"screen")])
            self.assertEqual(reader.status()["screen_choice"],"triple_r5")
            self.assertEqual(reader.status()["screen_seq"],1)
            self.assertEqual(reader.status()["seq"],1)
        finally:
            await reader.stop()
            os.close(w)

if __name__=="__main__":unittest.main()
