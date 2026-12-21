"""Minimal local-service manager; the actual Studio opens in the default browser."""
import logging
import os
import socket
import sys
import threading
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import messagebox

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
(ROOT / "storage").mkdir(exist_ok=True)
log = (ROOT / "storage" / "launcher.log").open("a", encoding="utf-8", buffering=1)
if sys.stdout is None:
    sys.stdout = log
if sys.stderr is None:
    sys.stderr = log
logging.basicConfig(stream=log, level=logging.INFO)

BG, CARD, BORDER = "#10161d", "#18222d", "#2b3946"
WHITE, MUTED, MINT = "#f2f7fa", "#a2b2c0", "#79ecd2"
root = tk.Tk()
root.title("AutoKlipCuan • Studio Manager")
root.geometry("470x248")
root.resizable(False, False)
root.configure(bg=BG)

def label(parent, text, size, color, weight="normal", bg=BG):
    return tk.Label(parent, text=text, font=("Segoe UI", size, weight), fg=color, bg=bg, anchor="w")

header = tk.Frame(root, bg=BG)
header.pack(fill="x", padx=24, pady=(18, 10))
mark = tk.Canvas(header, width=34, height=34, bg=BG, highlightthickness=0)
mark.pack(side="left", padx=(0, 10))
mark.create_rectangle(1, 1, 33, 33, outline="", fill=MINT)
mark.create_polygon(12, 8, 26, 17, 12, 26, fill=BG, outline="")
titles = tk.Frame(header, bg=BG)
titles.pack(side="left", fill="x", expand=True)
label(titles, "AutoKlipCuan", 19, WHITE, "bold").pack(anchor="w")
label(titles, "Studio Manager  /  V2.0", 9, MUTED).pack(anchor="w")

panel = tk.Frame(root, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
panel.pack(fill="x", padx=24, pady=(0, 12))
status = tk.StringVar(value="Menyiapkan studio")
detail = tk.StringVar(value="Editor akan terbuka otomatis di browser.")
status_row = tk.Frame(panel, bg=CARD)
status_row.pack(fill="x", padx=13, pady=(9, 1))
dot = tk.Label(status_row, text="●", fg="#f5c36a", bg=CARD, font=("Segoe UI", 11))
dot.pack(side="left", padx=(0, 6))
tk.Label(status_row, textvariable=status, bg=CARD, fg=WHITE, font=("Segoe UI", 11, "bold")).pack(side="left")
tk.Label(panel, textvariable=detail, bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w",
         wraplength=380, justify="left").pack(fill="x", padx=13, pady=(0, 9))

class Action(tk.Canvas):
    def __init__(self, parent, text, width, command, primary=False):
        super().__init__(parent, width=width, height=38, bg=BG, highlightthickness=0,
                         takefocus=True, cursor="hand2")
        self.width, self.command, self.primary, self.text = width, command, primary, text
        self.enabled = True
        self.hover = False
        self.bind("<Enter>", lambda e: self._state(True))
        self.bind("<Leave>", lambda e: self._state(False))
        self.bind("<Button-1>", self._activate)
        self.bind("<Return>", self._activate)
        self.bind("<space>", self._activate)
        self.bind("<FocusIn>", lambda e: self._paint())
        self.bind("<FocusOut>", lambda e: self._paint())
        self._paint()
    def _state(self, active):
        self.hover = active
        self._paint()
    def _activate(self, event=None):
        if self.enabled:
            self.command()
    def set(self, text, enabled=True):
        if self.text != text or self.enabled != enabled:
            self.text, self.enabled = text, enabled
            self.configure(cursor="hand2" if enabled else "arrow")
            self._paint()
    def _paint(self):
        self.delete("all")
        fill = ("#acf7e6" if self.hover else MINT) if self.primary else ("#293947" if self.hover else CARD)
        fg = BG if self.primary else WHITE
        if not self.enabled:
            fill, fg = CARD, MUTED
        outline = WHITE if self.focus_get() == self else BORDER
        x, y, r = self.width - 2, 36, 10
        self.create_polygon(1+r,1,x-r,1,x,1,x,1+r,x,y-r,x,y,x-r,y,1+r,y,1,y,1,y-r,1,1+r,1,1,
                            smooth=True, fill=fill, outline=outline, width=1)
        self.create_text(self.width/2, 19, text=self.text, fill=fg, font=("Segoe UI", 10, "bold"))

server = worker = None
opened = closing = False
error = None

def run():
    global server, error
    try:
        import uvicorn, app
        server = uvicorn.Server(uvicorn.Config(app.app, host="127.0.0.1", port=8000,
                                               log_config=None, timeout_graceful_shutdown=10))
        server.run()
    except BaseException:
        logging.exception("Server failed")
        error = "Server gagal dimulai. Lihat storage/launcher.log."

def set_status(title, description, color):
    status.set(title)
    detail.set(description)
    dot.configure(fg=color)

def start():
    global worker, server, opened, error
    if worker and worker.is_alive():
        return
    with socket.socket() as sock:
        sock.settimeout(.25)
        if sock.connect_ex(("127.0.0.1", 8000)) == 0:
            set_status("Port sedang digunakan", "Tutup server AutoKlipCuan lama, lalu Coba lagi.", "#ff928b")
            main_button.set("Coba lagi")
            return
    server = None
    opened = False
    error = None
    set_status("Menyiapkan studio", "Editor akan terbuka otomatis di browser.", "#f5c36a")
    main_button.set("Memulai...", False)
    worker = threading.Thread(target=run, name="akc-server", daemon=False)
    worker.start()

def open_editor():
    if not (server and server.started and worker and worker.is_alive() and not closing):
        if not (worker and worker.is_alive()) and not closing:
            start()
        return
    try:
        ok = webbrowser.open("http://127.0.0.1:8000/")
    except Exception:
        logging.exception("Browser launch failed")
        ok = False
    if ok:
        # The browser is the product UI; keep the manager in the taskbar.
        root.after(600, lambda: root.iconify() if not closing else None)
    else:
        root.deiconify()
        set_status("Studio siap", "Buka http://127.0.0.1:8000/ di browser Anda.", MINT)

def stop():
    global closing
    if closing:
        return
    if not worker or not worker.is_alive():
        root.destroy()
        return
    if not server:
        messagebox.showinfo("Tunggu", "Studio masih memulai. Tunggu hingga siap.", parent=root)
        return
    if not messagebox.askyesno("Tutup Studio", "Pastikan render dan download sudah selesai. Tutup studio sekarang?", parent=root):
        return
    closing = True
    set_status("Menghentikan studio", "Menunggu server lokal ditutup.", "#f5c36a")
    main_button.set("Menutup...", False)
    stop_button.set("Menunggu", False)
    server.should_exit = True

def tick():
    global opened
    if closing and worker and not worker.is_alive():
        root.destroy()
        return
    if worker and worker.is_alive() and server and server.started and not opened and not closing:
        opened = True
        set_status("Studio siap digunakan", "Server lokal aktif • 127.0.0.1:8000", MINT)
        main_button.set("Buka Studio")
        open_editor()
    elif worker and not worker.is_alive() and not closing:
        if main_button.text != "Coba lagi":
            root.deiconify()
            set_status("Studio tidak aktif", error or "Klik Coba lagi untuk memulai studio.", "#ff928b")
            main_button.set("Coba lagi")
    root.after(250, tick)

actions = tk.Frame(root, bg=BG)
actions.pack(fill="x", padx=24)
main_button = Action(actions, "Memulai...", 235, open_editor, primary=True)
main_button.pack(side="left")
main_button.set("Memulai...", False)
stop_button = Action(actions, "Tutup Studio", 172, stop)
stop_button.pack(side="right")
label(root, "Server hanya berjalan di komputer ini.", 9, MUTED).pack(anchor="w", padx=24, pady=(8, 0))
root.protocol("WM_DELETE_WINDOW", stop)
root.after(250, tick)
root.after(100, start)
root.mainloop()
