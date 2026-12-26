import io
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import main

URL="https://images.steamusercontent.com/ugc/123/"+"a"*40+"/"
PREVIEW=URL+"?imw=512&imh=512"
PNG=b"\x89PNG\r\n\x1a\n"+b"test"*100

def fake_curl(url, path):
    assert url==URL, url
    path.write_bytes(PNG)

class Tests(unittest.TestCase):
    def test_allowed_and_blocked_urls(self):
        self.assertEqual(main.original_url(PREVIEW),URL)
        self.assertEqual(main.original_url(URL+"?token=abc&imw=10"),URL+"?token=abc")
        for u in [URL.replace("images.steamusercontent.com","evil.example"),URL.replace("images.steamusercontent.com","127.0.0.1"),URL.replace("https:","file:"),URL.replace("images.steamusercontent.com","user@images.steamusercontent.com"),URL.replace("/ugc/","/anything/")]:
            with self.assertRaises(ValueError):main.check_url(u)
    def test_format_signatures(self):
        self.assertEqual(main.sniff(PNG),".png")
        self.assertEqual(main.sniff(b"\xff\xd8\xff"),".jpg")
        self.assertEqual(main.sniff(b"GIF89a"),".gif")
        with self.assertRaises(ValueError):main.sniff(b"<html>")
    def test_folder_created_and_exact_names_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d,patch.object(main,"curl_fetch",side_effect=fake_curl):
            folder=Path(d)/"Pictures"/"Steam Artwork"
            self.assertFalse(folder.exists())
            results=[main.save(PREVIEW,PREVIEW,folder,"Ada x Grace") for _ in range(5)]
            self.assertEqual([Path(x["path"]).name for x in results],["Ada x Grace.png","Ada x Grace_1.png","Ada x Grace_2.png","Ada x Grace_3.png","Ada x Grace_4.png"])
            self.assertTrue(all(Path(x["path"]).read_bytes()==PNG for x in results))
            self.assertTrue(all(x["size"]==len(PNG) for x in results))
            self.assertEqual(len(list(folder.iterdir())),5)
            with patch.object(main,"destination",return_value=folder):
                status=main.folder_status();self.assertEqual(status["count"],5);self.assertTrue(status["ok"])
    def test_fallback_same_original_not_thumbnail(self):
        with tempfile.TemporaryDirectory() as d,patch.object(main,"curl_fetch",side_effect=OSError("bad")),patch.object(main,"python_fetch",side_effect=fake_curl) as fallback:
            result=main.save(PREVIEW,PREVIEW,Path(d),"")
            self.assertEqual(fallback.call_args.args[0],URL)
            self.assertEqual(Path(result["path"]).name,"Steam_123_"+"a"*12+".png")
    def test_different_image_rejected(self):
        with self.assertRaises(ValueError):main.save(URL,PREVIEW.replace("/123/","/456/"),Path("/tmp"))
    def test_invalid_download_leaves_no_image(self):
        with tempfile.TemporaryDirectory() as d,patch.object(main,"curl_fetch",side_effect=lambda url,p:p.write_bytes(b"<html>not an image</html>")):
            with self.assertRaises(ValueError):main.save(PREVIEW,PREVIEW,Path(d),"x")
            self.assertEqual(list(Path(d).iterdir()),[])
    def test_both_folders_checked_created_independently(self):
        with tempfile.TemporaryDirectory() as d:
            art=Path(d)/"Pictures"/"Steam Artwork"
            screen=art.parent/"Steam Screenshots"
            with patch.object(main,"destination",return_value=art):
                status=main.folder_status()
                self.assertTrue(status["ok"])
                self.assertTrue(status["artwork"]["ok"] and status["screenshots"]["ok"])
                self.assertTrue(art.is_dir() and screen.is_dir())
                self.assertEqual(status["screenshots"]["path"],str(screen))
                self.assertEqual(list(art.iterdir()),[])
                self.assertEqual(list(screen.iterdir()),[])
                art.rmdir();art.write_text("not a folder")
                screen.rmdir()
                status=main.folder_status()
                self.assertFalse(status["ok"])
                self.assertFalse(status["artwork"]["ok"])
                self.assertTrue(status["screenshots"]["ok"])
                self.assertTrue(screen.is_dir())
    def test_folder_write_probe_and_safe_title(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)/"a"/"b"
            main.prepare_folder(folder)
            self.assertTrue(folder.is_dir());self.assertEqual(list(folder.iterdir()),[])
        t=main.safe_title("../../bad:file.jpg",URL)
        self.assertNotIn("/",t);self.assertNotIn(":",t)
class CaptureRPC(unittest.IsolatedAsyncioTestCase):
    async def test_manual_capture_has_no_three_second_delay(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)/"Steam Screenshots"
            with patch.object(main,"screen_destination",return_value=folder),patch.object(main,"capture_composed_screen",return_value={"ok":True,"path":str(folder/"test.png"),"size":100}) as capture:
                result=await asyncio.wait_for(main.Plugin().capture_screen(),timeout=.8)
            self.assertTrue(result["ok"])
            capture.assert_called_once_with(folder)
            self.assertFalse(main._screen_busy)

if __name__=="__main__":unittest.main()
