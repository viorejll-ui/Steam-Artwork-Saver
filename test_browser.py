"""Regression: the displayed Steam webview may not own DOM focus in Gaming Mode."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import aiohttp
import main

URL = "https://images.steamusercontent.com/ugc/123/" + "a"*40 + "/"
ITEM = {"url": URL, "preview": URL+"?imw=512", "fraction": .4, "score": 400000}
TARGET = {
    "url": "https://steamcommunity.com/sharedfiles/filedetails/?id=123",
    "webSocketDebuggerUrl": "ws://localhost:8080/devtools/page/test"
}

class Context:
    def __init__(self, value):
        self.value = value
    async def __aenter__(self):
        return self.value
    async def __aexit__(self, *exc):
        return False

class Session:
    def __init__(self, target=TARGET, items=None, active=False, page_title="Steam Community :: Artwork :: Example", page_url=None, visibility="visible", targets=None):
        self.target = target
        self.targets=targets or [target]
        self.visibility=visibility
        self.items = [ITEM] if items is None else items
        self.active = active
        self.page_title=page_title
        self.page_url=page_url or target["url"]
        self.connections = []
        self.evaluations = []
    def get(self, url, **kwargs):
        assert url == "http://127.0.0.1:8080/json"
        assert kwargs["allow_redirects"] is False
        return Context(self)
    async def json(self, **kwargs):
        return self.targets
    def ws_connect(self, address, **kwargs):
        self.connections.append(address)
        return Context(self)
    async def send_json(self, payload):
        assert payload["method"] == "Runtime.evaluate"
        assert payload["params"]["returnByValue"] is True
        self.evaluations.append(payload["params"]["expression"])
    async def receive(self, **kwargs):
        value={"active":self.active,"items":self.items,"pageURL":self.page_url,"pageTitle":self.page_title,"pageVisibility":self.visibility}
        payload={"id":1,"result":{"result":{"value":value}}}
        return SimpleNamespace(type=aiohttp.WSMsgType.TEXT,data=json.dumps(payload))

class BrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_unfocused_webview_same_for_manual_and_shortcut(self):
        session=Session(active=False)
        with patch.object(aiohttp, "ClientSession", return_value=Context(session)):
            plugin=main.Plugin()
            manual=await plugin.scan_community()
            automatic=await plugin.scan_hotkey(TARGET["url"])
        self.assertEqual(manual["items"],automatic["items"])
        self.assertEqual(manual["items"],[ITEM])
        self.assertEqual(len(session.evaluations),2)
        self.assertIn(session.evaluations[0],session.evaluations[1])

    async def test_unrelated_webview_not_scanned(self):
        session=Session(target={**TARGET,"url":"https://example.com/"})
        with patch.object(aiohttp, "ClientSession", return_value=Context(session)):
            self.assertEqual((await main.Plugin().scan_hotkey(TARGET["url"]))["items"],[])
        self.assertEqual(session.connections,[])

    async def test_non_steam_image_rejected(self):
        bad={**ITEM,"url":"https://example.com/image.jpg"}
        session=Session(items=[bad])
        with patch.object(aiohttp, "ClientSession", return_value=Context(session)):
            self.assertEqual((await main.Plugin().scan_hotkey(TARGET["url"]))["items"],[])

    async def test_old_tab_not_scanned(self):
        session=Session(target={**TARGET,"url":TARGET["url"].replace("123","999")})
        with patch.object(aiohttp, "ClientSession", return_value=Context(session)):
            self.assertEqual((await main.Plugin().scan_hotkey(TARGET["url"]))["items"],[])
        self.assertEqual(session.connections,[])

    async def test_guide_sharedfiles_not_artwork(self):
        session=Session(page_title="Steam Community :: Guide :: Artwork tutorial")
        with patch.object(aiohttp, "ClientSession", return_value=Context(session)):
            self.assertEqual((await main.Plugin().scan_hotkey(TARGET["url"]))["items"],[])

    async def test_navigation_during_scan(self):
        session=Session(page_url=TARGET["url"].replace("123","456"))
        with patch.object(aiohttp, "ClientSession", return_value=Context(session)):
            self.assertEqual((await main.Plugin().scan_hotkey(TARGET["url"]))["items"],[])

    async def test_gallery_and_russian_title(self):
        url="https://steamcommunity.com/app/2050650/images/"
        session=Session(target={**TARGET,"url":url},page_title="Resident Evil 4")
        with patch.object(aiohttp, "ClientSession", return_value=Context(session)):
            self.assertEqual((await main.Plugin().scan_hotkey(url))["items"],[ITEM])
        session=Session(page_title="Сообщество Steam :: Скриншот :: Hunk")
        with patch.object(aiohttp, "ClientSession", return_value=Context(session)):
            self.assertEqual((await main.Plugin().scan_hotkey(TARGET["url"]))["items"],[ITEM])

    async def test_no_scope_no_scan(self):
        with patch.object(aiohttp, "ClientSession") as client:
            self.assertEqual((await main.Plugin().scan_hotkey())["items"],[])
            self.assertEqual((await main.Plugin().scan_community("https://store.steampowered.com/"))["items"],[])
            client.assert_not_called()

    async def test_external_visible_without_focus(self):
        session=Session(active=False)
        with patch.object(aiohttp, "ClientSession", return_value=Context(session)):
            result=await main.Plugin().scan_community(None,True)
        self.assertEqual(result["items"],[ITEM])

    async def test_external_hidden_old_artwork_ignored(self):
        session=Session(visibility="hidden")
        with patch.object(aiohttp, "ClientSession", return_value=Context(session)):
            self.assertEqual((await main.Plugin().scan_community(None,True))["items"],[])

    async def test_external_non_media_not_scanned(self):
        session=Session(target={**TARGET,"url":"https://steamcommunity.com/app/2050650/discussions/"})
        with patch.object(aiohttp, "ClientSession", return_value=Context(session)):
            self.assertEqual((await main.Plugin().scan_community(None,True))["items"],[])
        self.assertEqual(session.connections,[])

    async def test_external_duplicate_visible_targets_collapsed(self):
        session=Session(targets=[TARGET,{**TARGET,"webSocketDebuggerUrl":"ws://localhost:8080/devtools/page/second"}])
        with patch.object(aiohttp, "ClientSession", return_value=Context(session)):
            result=await main.Plugin().scan_community(None,True)
        # Multiple browser representations of the same original are safe.
        self.assertEqual(result["items"],[ITEM])

    async def test_external_native_viewer(self):
        url="https://steamloopback.host/routes/externalweb"
        session=Session(target={**TARGET,"url":url},visibility="hidden")
        with patch.object(aiohttp, "ClientSession", return_value=Context(session)):
            self.assertEqual((await main.Plugin().scan_community(None,True))["items"],[ITEM])

    async def test_external_direct_image(self):
        session=Session(target={**TARGET,"url":URL},items=[])
        with patch.object(aiohttp, "ClientSession", return_value=Context(session)):
            result=await main.Plugin().scan_community(None,True)
        self.assertEqual(result["items"][0]["url"],URL)

    async def test_exact_direct_image(self):
        session=Session(target={**TARGET,"url":URL},items=[],visibility="hidden")
        with patch.object(aiohttp, "ClientSession", return_value=Context(session)):
            result=await main.Plugin().scan_community(URL)
        self.assertEqual(result["items"][0]["url"],URL)
