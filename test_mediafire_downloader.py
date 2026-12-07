import importlib.util
import os
from pathlib import Path
from contextlib import closing
import queue
import sqlite3
import tempfile
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location(
    "mediafire_downloader", Path(__file__).with_name("mediafire_downloader.py")
)
if spec is None or spec.loader is None:
    raise ImportError("Could not load Mediafire_Downloader.py")
downloader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(downloader)


class DownloadTests(unittest.TestCase):
    @patch.object(downloader.subprocess, "run")
    def test_idm_receives_save_directory(self, run):
        downloader.IDM("C:\\Downloads", "IDMan.exe").download("https://example.com/file")
        run.assert_called_once_with(
            ["IDMan.exe", "/d", "https://example.com/file", "/p", "C:\\Downloads"],
            check=True,
        )

    @patch.object(downloader.requests, "get")
    def test_direct_download_writes_to_selected_directory(self, get):
        get.return_value.status_code = 200
        get.return_value.content = b"file content"
        with tempfile.TemporaryDirectory() as temp_dir:
            downloader.Downloader(temp_dir).download("https://example.com/file.txt")
            self.assertEqual(Path(temp_dir, "file.txt").read_bytes(), b"file content")

    @patch.object(downloader.Downloader, "download")
    @patch.object(downloader.Downloader, "get_link")
    def test_direct_download_continues_after_url_failure(self, get_link, download):
        get_link.side_effect = [ValueError("bad link"), "https://example.com/file.txt"]
        messages = []
        failures = downloader.Downloader("downloads").process_downloads(["bad", "good"], messages.append)
        self.assertEqual(failures, 1)
        download.assert_called_once_with("https://example.com/file.txt")
        self.assertTrue(any("bad link" in message for message in messages))

    @patch.object(downloader.IDM, "download")
    @patch.object(downloader.IDM, "get_link", return_value="https://example.com/file.txt")
    def test_idm_download_is_submitted(self, get_link, idm_download):
        messages = []
        failures = downloader.IDM("downloads", "IDMan.exe").process_downloads(["url"], messages.append)
        self.assertEqual(failures, 0)
        idm_download.assert_called_once_with("https://example.com/file.txt")
        self.assertIn("> Download submitted", messages)

    def test_worker_reports_unexpected_errors_and_finishes(self):
        manager = Mock()
        manager.process_downloads.side_effect = RuntimeError("unexpected")
        messages = queue.Queue()
        downloader.run_downloads(manager, ["url"], messages)
        self.assertIn("unexpected", messages.get_nowait())
        self.assertIsNone(messages.get_nowait())

    @patch.object(downloader.os.path, "isdir", return_value=False)
    def test_invalid_directory_is_reported(self, isdir):
        with self.assertRaisesRegex(ValueError, "existing save directory"):
            downloader.create_downloader("Direct", "missing", "")

    @patch.object(downloader.NDM, "download")
    @patch.object(downloader.NDM, "get_link", return_value="https://example.com/file.txt")
    def test_neat_routes_links_without_using_idm_or_save_directory(self, get_link, ndm_download):
        messages = []
        failures = downloader.NDM().process_downloads(["url"], messages.append)
        self.assertEqual(failures, 0)
        ndm_download.assert_called_once_with("https://example.com/file.txt")
        self.assertIn("> Download submitted", messages)

    def test_neat_does_not_require_idm_or_save_directory(self):
        self.assertIsInstance(downloader.create_downloader("Neat Download Manager", "", ""), downloader.NDM)

    @patch.object(downloader.os.path, "isfile", return_value=True)
    @patch.object(downloader.os.path, "isdir", return_value=True)
    @patch.object(downloader.subprocess, "run")
    def test_idm_selection_preserves_selected_paths(self, run, isdir, isfile):
        manager = downloader.create_downloader("IDM", "downloads", "IDMan.exe")
        manager.download("https://example.com/file")
        run.assert_called_once_with(
            ["IDMan.exe", "/d", "https://example.com/file", "/p", "downloads"], check=True
        )

    def test_neat_submission_requires_new_database_entry(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            os.mkdir(os.path.join(temp_dir, "NeatDM"))
            db_path = os.path.join(temp_dir, "NeatDM", "NeatDB.db")
            with closing(sqlite3.connect(db_path)) as db:
                db.execute("CREATE TABLE downloads (id INTEGER PRIMARY KEY, url TEXT)")
                db.execute("INSERT INTO downloads VALUES (1, 'https://example.com/file')")
                db.commit()
            connection = Mock()
            connection.getsubprotocol.return_value = "neatextension.v1"

            def insert_download(payload):
                with closing(sqlite3.connect(db_path)) as db:
                    db.execute("INSERT INTO downloads VALUES (2, 'https://example.com/file')")
                    db.commit()

            connection.send.side_effect = insert_download
            with patch.dict(os.environ, {"APPDATA": temp_dir}), \
                    patch.object(downloader.websocket, "create_connection", return_value=connection):
                downloader.NDM().download("https://example.com/file")
            connection.send.assert_called_once_with(
                "1:GET\r\n2:https://example.com/file\r\n6:normal\r\n"
            )
            connection.close.assert_called_once_with()

    def test_neat_unconfirmed_submission_is_reported(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            os.mkdir(os.path.join(temp_dir, "NeatDM"))
            db_path = os.path.join(temp_dir, "NeatDM", "NeatDB.db")
            with closing(sqlite3.connect(db_path)) as db:
                db.execute("CREATE TABLE downloads (id INTEGER PRIMARY KEY, url TEXT)")
                db.execute("INSERT INTO downloads VALUES (1, 'https://example.com/file')")
                db.commit()
            connection = Mock()
            connection.getsubprotocol.return_value = "neatextension.v1"
            with patch.dict(os.environ, {"APPDATA": temp_dir}), \
                    patch.object(downloader.websocket, "create_connection", return_value=connection), \
                    patch.object(downloader.time, "monotonic", side_effect=[0, 6]):
                with self.assertRaisesRegex(RuntimeError, "did not confirm"):
                    downloader.NDM().download("https://example.com/file")


class GuiTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f"Tkinter display unavailable: {e}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def widgets(self, parent):
        for child in parent.winfo_children():
            yield child
            yield from self.widgets(child)

    def test_neat_gui_submits_trimmed_urls_and_reports_completion(self):
        downloader.build_app(self.root, {"save_dir": "", "IDM_path": ""}, " url1 \n\n url2 ")
        widgets = list(self.widgets(self.root))
        manager = next(w for w in widgets if isinstance(w, ttk.Combobox))
        start = next(w for w in widgets if isinstance(w, ttk.Button) and w.cget("text") == "Download")
        output = [w for w in widgets if isinstance(w, tk.Text)][1]
        manager.set("Neat Download Manager")
        with patch.object(downloader.NDM, "get_link", side_effect=lambda url: "https://example.com/" + url), \
                patch.object(downloader.NDM, "download") as download, \
                patch.object(downloader.time, "sleep"):
            start.invoke()
            deadline = time.monotonic() + 5
            while str(start["state"]) == "disabled" and time.monotonic() < deadline:
                self.root.update()
            self.assertEqual(str(start["state"]), "normal")
            self.assertEqual(download.call_count, 2)
            self.assertEqual([call.args[0] for call in download.call_args_list],
                             ["https://example.com/url1", "https://example.com/url2"])
            self.assertIn("2 submitted to Neat Download Manager, 0 failed", output.get("1.0", "end"))

    def test_gui_reports_invalid_save_directory(self):
        downloader.build_app(self.root, {"save_dir": "", "IDM_path": ""}, "url")
        start = next(w for w in self.widgets(self.root)
                     if isinstance(w, ttk.Button) and w.cget("text") == "Download")
        with patch.object(downloader.messagebox, "showerror") as showerror:
            start.invoke()
        showerror.assert_called_once_with("Invalid input", "Select an existing save directory.")


if __name__ == "__main__":
    unittest.main()
