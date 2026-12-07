import json
import requests
import subprocess
from bs4 import BeautifulSoup
from contextlib import closing
import os
from pathlib import Path
import queue
import sqlite3
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
import websocket


class Downloader:
    success_message = "> Download successful"
    finished_action = "downloaded"
    delay = 0

    def __init__(self, save_dir):
        self.save_dir = save_dir

    @staticmethod
    def get_link(url):
        """Parse the MediaFire URL to get the download link."""
        res = requests.get(url)
        if res.status_code == 200:
            soup = BeautifulSoup(res.content, 'html.parser')
            tag = soup.find(class_='input popsok')
            return tag['href']
        raise Exception(f"Error {res.status_code}: Failed to find url")

    def download(self, url):
        res = requests.get(url, stream=True)
        if res.status_code == 200:
            save_path = os.path.join(self.save_dir, url.split('/')[-1])
            with open(save_path, 'wb') as f:
                f.write(res.content)
        else:
            raise Exception(f"Error {res.status_code}: Download link invalid")

    def process_downloads(self, urls, report):
        failures = 0
        for index, url in enumerate(urls):
            try:
                if self.delay and index:
                    time.sleep(self.delay)
                download_link = self.get_link(url)
                report("Downloading " + download_link.split('/')[-1])
                self.download(download_link)
                report(self.success_message)
            except Exception as e:
                failures += 1
                report(f"Error processing {url}: {e}")
        return failures


class IDM(Downloader):
    success_message = "> Download submitted"
    finished_action = "submitted to IDM"

    def __init__(self, save_dir, idm_path):
        super().__init__(save_dir)
        self.idm_path = idm_path

    def download(self, url):
        subprocess.run([self.idm_path, '/d', url, '/p', self.save_dir], check=True)


class NDM(Downloader):
    success_message = "> Download submitted"
    finished_action = "submitted to Neat Download Manager"
    delay = 1

    def __init__(self):
        super().__init__("")

    def download(self, url):
        """Submit a link through Neat Download Manager's browser-extension interface."""
        if "\r" in url or "\n" in url:
            raise ValueError("Neat download URLs cannot contain newlines")
        db_path = Path(os.environ["APPDATA"]) / "NeatDM" / "NeatDB.db"
        with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            previous_id = db.execute("SELECT COALESCE(MAX(id), 0) FROM downloads").fetchone()[0]
            connection = websocket.create_connection(
                "ws://127.0.0.1:10007/download",
                subprotocols=["neatextension.v1"],
                timeout=5,
            )
            try:
                if connection.getsubprotocol() != "neatextension.v1":
                    raise RuntimeError("Neat Download Manager rejected the WebSocket subprotocol")
                connection.send(f"1:GET\r\n2:{url}\r\n6:normal\r\n")
            finally:
                connection.close()

            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                row = db.execute(
                    "SELECT id FROM downloads WHERE id > ? AND url = ? LIMIT 1",
                    (previous_id, url),
                ).fetchone()
                if row:
                    return
                time.sleep(0.1)
        raise RuntimeError(
            "Neat did not confirm the download. Check Neat before retrying; it may appear later."
        )


def create_downloader(manager, save_dir, idm_path):
    if manager not in ("Direct", "IDM", "Neat Download Manager"):
        raise ValueError(f"Unknown download method: {manager}")
    if manager != "Neat Download Manager" and not os.path.isdir(save_dir):
        raise ValueError("Select an existing save directory.")
    if manager == "IDM":
        if not os.path.isfile(idm_path):
            raise ValueError("Select an existing IDM executable.")
        return IDM(save_dir, idm_path)
    if manager == "Neat Download Manager":
        return NDM()
    return Downloader(save_dir)


def run_downloads(downloader, urls, messages):
    try:
        failures = downloader.process_downloads(urls, messages.put)
        messages.put(f"Finished: {len(urls) - failures} {downloader.finished_action}, {failures} failed.")
    except Exception as e:
        messages.put(f"Download processing failed: {e}")
    finally:
        messages.put(None)


def build_app(root, config, initial_urls):
    root.title("MediaFire Downloader")
    messages = queue.Queue()
    running = False

    def select_idm():
        path = filedialog.askopenfilename(
            title="Select IDM executable",
            filetypes=[("Executable files", "*.exe"), ("All files", "*.*")],
        )
        if path:
            idm_path.set(path)

    def select_directory():
        path = filedialog.askdirectory(title="Select save directory")
        if path:
            save_dir.set(path)

    def log(message):
        output.configure(state="normal")
        output.insert("end", message + "\n")
        output.see("end")
        output.configure(state="disabled")

    def start_downloads():
        nonlocal running
        urls = [url.strip() for url in url_input.get("1.0", "end").splitlines() if url.strip()]
        if not urls:
            messagebox.showerror("Invalid input", "Enter at least one MediaFire URL.")
            return
        try:
            downloader = create_downloader(manager.get(), save_dir.get().strip(), idm_path.get().strip())
        except ValueError as e:
            messagebox.showerror("Invalid input", str(e))
            return

        running = True
        start_button.configure(state="disabled")
        log("Starting downloads...")
        threading.Thread(
            target=run_downloads, args=(downloader, urls, messages), daemon=True
        ).start()
        root.after(100, poll_messages)

    def poll_messages():
        nonlocal running
        while True:
            try:
                message = messages.get_nowait()
            except queue.Empty:
                break
            if message is None:
                running = False
                start_button.configure(state="normal")
                return
            log(message)
        root.after(100, poll_messages)

    def close():
        if running and not messagebox.askyesno(
            "Downloads in progress", "Close and stop processing the remaining URLs?"
        ):
            return
        root.destroy()

    frame = ttk.Frame(root, padding=12)
    frame.grid(sticky="nsew")
    root.columnconfigure(0, weight=1)
    root.rowconfigure(0, weight=1)
    frame.columnconfigure(1, weight=1)
    frame.rowconfigure(1, weight=1)
    frame.rowconfigure(6, weight=1)

    ttk.Label(frame, text="MediaFire URLs (one per line)").grid(
        row=0, column=0, columnspan=3, sticky="w"
    )
    url_input = scrolledtext.ScrolledText(frame, width=70, height=8)
    url_input.grid(row=1, column=0, columnspan=3, sticky="nsew", pady=(0, 8))
    url_input.insert("1.0", initial_urls)

    idm_path = tk.StringVar(value=config.get("IDM_path", ""))
    save_dir = tk.StringVar(value=config.get("save_dir", ""))
    manager = tk.StringVar(value="IDM" if idm_path.get() else "Direct")
    ttk.Label(frame, text="Download method").grid(row=2, column=0, sticky="w")
    ttk.Combobox(
        frame, textvariable=manager, state="readonly",
        values=("Direct", "IDM", "Neat Download Manager"),
    ).grid(row=2, column=1, sticky="ew")
    ttk.Label(frame, text="IDM executable").grid(row=3, column=0, sticky="w")
    ttk.Entry(frame, textvariable=idm_path).grid(row=3, column=1, sticky="ew")
    ttk.Button(frame, text="Browse...", command=select_idm).grid(row=3, column=2)
    ttk.Label(frame, text="Save directory (Direct/IDM)").grid(row=4, column=0, sticky="w")
    ttk.Entry(frame, textvariable=save_dir).grid(row=4, column=1, sticky="ew")
    ttk.Button(frame, text="Browse...", command=select_directory).grid(row=4, column=2)

    start_button = ttk.Button(frame, text="Download", command=start_downloads)
    start_button.grid(row=5, column=0, columnspan=3, pady=8)
    output = scrolledtext.ScrolledText(frame, width=70, height=8, state="disabled")
    output.grid(row=6, column=0, columnspan=3, sticky="nsew")
    root.protocol("WM_DELETE_WINDOW", close)


def main():
    root = tk.Tk()
    try:
        with open('./config.json', 'r') as f:
            config = json.load(f)
    except (OSError, ValueError) as e:
        messagebox.showerror("Configuration error", f"Could not read config.json: {e}")
        root.destroy()
        return

    try:
        with open(config["urls_path"], 'r') as f:
            initial_urls = f.read()
    except (OSError, KeyError) as e:
        messagebox.showwarning("URLs unavailable", f"Could not load URLs: {e}\nEnter URLs below.")
        initial_urls = ""
    build_app(root, config, initial_urls)
    root.mainloop()


if __name__ == "__main__":
    main()
