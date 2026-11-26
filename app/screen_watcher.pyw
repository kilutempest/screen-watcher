"""Screen Watcher - alerts you when a word appears in a chosen area of the screen."""

import ctypes
import json
import os
import queue
import re
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

APP_NAME = "Screen Watcher"
APP_DIR = Path(__file__).resolve().parent          # ...\ScreenWatcher\app
ROOT = APP_DIR.parent                               # ...\ScreenWatcher  (bundled Python lives here)
LIB_BIN = ROOT / "Library" / "bin"

# ---- bundled runtime wiring (must happen before importing tkinter / PIL) ----
if LIB_BIN.is_dir():
    os.environ["PATH"] = str(LIB_BIN) + os.pathsep + os.environ.get("PATH", "")
    try:
        os.add_dll_directory(str(LIB_BIN))
    except Exception:
        pass
for var, sub in (("TCL_LIBRARY", "tcl8.6"), ("TK_LIBRARY", "tk8.6")):
    p = ROOT / "Library" / "lib" / sub
    if p.is_dir():
        os.environ[var] = str(p)
TESSDATA = ROOT / "share" / "tessdata"
if TESSDATA.is_dir():
    os.environ["TESSDATA_PREFIX"] = str(TESSDATA)

# Real pixel coordinates on scaled displays
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

import tkinter as tk
from tkinter import ttk, messagebox

import mss
import pytesseract
from PIL import Image, ImageOps, ImageTk

try:
    import winsound
except ImportError:
    winsound = None

TESSERACT_EXE = LIB_BIN / "tesseract.exe"
if TESSERACT_EXE.exists():
    pytesseract.pytesseract.tesseract_cmd = str(TESSERACT_EXE)

DATA_DIR = Path(os.environ.get("APPDATA", Path.home())) / "ScreenWatcher"
DATA_DIR.mkdir(parents=True, exist_ok=True)
SETTINGS_FILE = DATA_DIR / "settings.json"
LOG_FILE = DATA_DIR / "error.log"

DEFAULTS = {
    "words": "online",
    "whole_word": True,
    "region": None,
    "interval": 2.0,
    "sound": True,
    "popup": True,
    "stop_after_alert": False,
    "autostart_watching": False,
    "run_at_login": False,
}

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def load_settings():
    s = dict(DEFAULTS)
    try:
        s.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
    except Exception:
        pass
    return s


def save_settings(s):
    SETTINGS_FILE.write_text(json.dumps(s, indent=2), encoding="utf-8")


def set_run_at_login(enabled):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if enabled:
                pyw = ROOT / "pythonw.exe"
                cmd = f'"{pyw}" "{Path(__file__).resolve()}" --minimized'
                winreg.SetValueEx(k, "ScreenWatcher", 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(k, "ScreenWatcher")
                except FileNotFoundError:
                    pass
    except Exception as e:
        messagebox.showerror(APP_NAME, f"Couldn't change the startup setting:\n{e}")


def build_pattern(words, whole_word):
    parts = [w.strip() for w in words.split(",") if w.strip()]
    if not parts:
        return None
    alts = "|".join(re.escape(p) for p in parts)
    if whole_word:
        return re.compile(rf"(?<![A-Za-z0-9])(?:{alts})(?![A-Za-z0-9])", re.IGNORECASE)
    return re.compile(alts, re.IGNORECASE)


def ocr_region(sct, region):
    shot = sct.grab(region)
    img = Image.frombytes("RGB", shot.size, shot.rgb)
    scale = 3 if max(img.size) < 1000 else (2 if max(img.size) < 2000 else 1)
    if scale > 1:
        img_big = img.resize((img.width * scale, img.height * scale), Image.LANCZOS)
    else:
        img_big = img
    gray = ImageOps.autocontrast(ImageOps.grayscale(img_big))
    texts = []
    for variant in (gray, ImageOps.invert(gray)):   # handles dark-mode text too
        texts.append(pytesseract.image_to_string(variant, config="--psm 6"))
    return "\n".join(texts), img


# ----------------------------------------------------------- worker thread --
class Watcher(threading.Thread):
    def __init__(self, region, pattern, interval, out_q):
        super().__init__(daemon=True)
        self.region, self.pattern, self.interval, self.q = region, pattern, interval, out_q
        self.stop_evt = threading.Event()

    def run(self):
        was_present = False
        try:
            with mss.mss() as sct:
                while not self.stop_evt.is_set():
                    try:
                        text, img = ocr_region(sct, self.region)
                    except Exception as e:
                        self.q.put(("error", str(e)))
                        self.stop_evt.wait(max(self.interval, 3))
                        continue
                    m = self.pattern.search(text)
                    present = bool(m)
                    self.q.put(("tick", present, text, img))
                    if present and not was_present:
                        self.q.put(("found", m.group(0)))
                    was_present = present
                    self.stop_evt.wait(self.interval)
        except Exception as e:
            self.q.put(("error", str(e)))


# ------------------------------------------------------------- area picker --
def pick_region(master):
    with mss.mss() as sct:
        mon = sct.monitors[0]
        prim = sct.monitors[1]
        shot = sct.grab(mon)
    img = Image.frombytes("RGB", shot.size, shot.rgb)
    dimmed = Image.blend(img, Image.new("RGB", img.size, "black"), 0.45)

    top = tk.Toplevel(master)
    top.overrideredirect(True)
    top.geometry(f"{mon['width']}x{mon['height']}+{mon['left']}+{mon['top']}")
    top.attributes("-topmost", True)
    photo = ImageTk.PhotoImage(dimmed)
    bright = {}
    c = tk.Canvas(top, width=mon["width"], height=mon["height"], highlightthickness=0, cursor="cross")
    c.pack()
    c.create_image(0, 0, anchor="nw", image=photo)
    hx = prim["left"] - mon["left"] + prim["width"] // 2
    hy = prim["top"] - mon["top"] + 50
    c.create_text(hx + 2, hy + 2, text="Drag a box around the area to watch   ·   Esc to cancel",
                  fill="black", font=("Segoe UI", 20, "bold"))
    c.create_text(hx, hy, text="Drag a box around the area to watch   ·   Esc to cancel",
                  fill="white", font=("Segoe UI", 20, "bold"))

    st = {}

    def down(e):
        st["x0"], st["y0"] = e.x, e.y
        st["rect"] = c.create_rectangle(e.x, e.y, e.x, e.y, outline="#22e07a", width=3)

    def move(e):
        if "rect" not in st:
            return
        x0, y0 = st["x0"], st["y0"]
        x1, y1 = e.x, e.y
        c.coords(st["rect"], x0, y0, x1, y1)
        # show the undimmed screen inside the box
        l, t, r, b = min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)
        if r - l > 2 and b - t > 2:
            bright["img"] = ImageTk.PhotoImage(img.crop((l, t, r, b)))
            if "id" in bright:
                c.delete(bright["id"])
            bright["id"] = c.create_image(l, t, anchor="nw", image=bright["img"])
            c.tag_raise(st["rect"])

    def up(e):
        if "x0" in st:
            x0, y0 = st["x0"], st["y0"]
            st["box"] = (min(x0, e.x), min(y0, e.y), max(x0, e.x), max(y0, e.y))
        top.destroy()

    c.bind("<ButtonPress-1>", down)
    c.bind("<B1-Motion>", move)
    c.bind("<ButtonRelease-1>", up)
    top.bind("<Escape>", lambda e: top.destroy())
    top.focus_force()
    top.grab_set()
    master.wait_window(top)

    box = st.get("box")
    if not box or box[2] - box[0] < 5 or box[3] - box[1] < 5:
        return None
    return {"left": mon["left"] + box[0], "top": mon["top"] + box[1],
            "width": box[2] - box[0], "height": box[3] - box[1]}


# ------------------------------------------------------------------- alert --
class Alert:
    def __init__(self, master, word, sound, popup, on_close):
        self.stop = threading.Event()
        self.on_close = on_close
        if sound and winsound:
            threading.Thread(target=self._beep, daemon=True).start()
        self.win = None
        if popup:
            w = tk.Toplevel(master)
            self.win = w
            w.title(APP_NAME)
            w.attributes("-topmost", True)
            w.configure(bg="#101418")
            w.resizable(False, False)
            tk.Label(w, text=f"“{word}” appeared!", fg="#22e07a", bg="#101418",
                     font=("Segoe UI", 26, "bold")).pack(padx=48, pady=(30, 4))
            tk.Label(w, text=datetime.now().strftime("Detected at %H:%M:%S"), fg="#9aa4ad",
                     bg="#101418", font=("Segoe UI", 11)).pack()
            ttk.Button(w, text="Dismiss", command=self.close).pack(pady=24, ipadx=18, ipady=4)
            w.protocol("WM_DELETE_WINDOW", self.close)
            w.bind("<Return>", lambda e: self.close())
            w.bind("<Escape>", lambda e: self.close())
            w.update_idletasks()
            x = (w.winfo_screenwidth() - w.winfo_width()) // 2
            y = (w.winfo_screenheight() - w.winfo_height()) // 3
            w.geometry(f"+{x}+{y}")
            w.lift()
            w.focus_force()
            self._flash(master)
        elif sound:
            # no popup: play a few times then stop
            master.after(6000, self.close)

    def _flash(self, master):
        try:
            hwnd = ctypes.windll.user32.GetParent(self.win.winfo_id())

            class FLASHWINFO(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("hwnd", ctypes.c_void_p),
                            ("dwFlags", ctypes.c_uint), ("uCount", ctypes.c_uint),
                            ("dwTimeout", ctypes.c_uint)]
            fi = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, 3 | 12, 0, 0)  # all + until foreground
            ctypes.windll.user32.FlashWindowEx(ctypes.byref(fi))
        except Exception:
            pass

    def _beep(self):
        while not self.stop.is_set():
            winsound.PlaySound("SystemExclamation", winsound.SND_ALIAS)
            self.stop.wait(1.2)

    def close(self):
        self.stop.set()
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
            self.win = None
        cb, self.on_close = self.on_close, None
        if cb:
            cb()


# --------------------------------------------------------------------- GUI --
class App:
    def __init__(self, root, minimized=False):
        self.root = root
        self.s = load_settings()
        self.q = queue.Queue()
        self.watcher = None
        self.alert = None
        self.preview_img = None

        root.title(APP_NAME)
        root.resizable(False, False)
        ico = APP_DIR / "icon.ico"
        if ico.exists():
            try:
                root.iconbitmap(str(ico))
            except Exception:
                pass
        style = ttk.Style()
        try:
            style.theme_use("vista")
        except Exception:
            pass
        style.configure("Big.TButton", font=("Segoe UI", 11, "bold"), padding=(10, 6))
        style.configure("Hdr.TLabel", font=("Segoe UI", 10, "bold"))

        pad = {"padx": 12, "pady": 4}
        main = ttk.Frame(root, padding=12)
        main.grid(sticky="nsew")

        # --- what to watch for
        ttk.Label(main, text="Text to watch for", style="Hdr.TLabel").grid(row=0, column=0, sticky="w")
        self.words_var = tk.StringVar(value=self.s["words"])
        ttk.Entry(main, textvariable=self.words_var, width=42, font=("Segoe UI", 11)).grid(
            row=1, column=0, columnspan=2, sticky="we", pady=(2, 0))
        ttk.Label(main, text="Separate several words with commas, e.g.  online, available",
                  foreground="#6b7280").grid(row=2, column=0, columnspan=2, sticky="w")
        self.whole_var = tk.BooleanVar(value=self.s["whole_word"])
        ttk.Checkbutton(main, text='Whole word only (so "offline" won\'t match "online")',
                        variable=self.whole_var).grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 8))

        # --- area
        ttk.Label(main, text="Screen area", style="Hdr.TLabel").grid(row=4, column=0, sticky="w")
        area_row = ttk.Frame(main)
        area_row.grid(row=5, column=0, columnspan=2, sticky="we", pady=(2, 0))
        ttk.Button(area_row, text="Select area…", command=self.select_area).pack(side="left")
        self.area_lbl = ttk.Label(area_row, text="", foreground="#374151")
        self.area_lbl.pack(side="left", padx=10)
        self.preview = tk.Label(main, bg="#e5e7eb", width=48, height=6, text="No area selected",
                                fg="#6b7280", relief="flat")
        self.preview.grid(row=6, column=0, columnspan=2, sticky="we", pady=(6, 8))

        # --- options
        ttk.Label(main, text="Options", style="Hdr.TLabel").grid(row=7, column=0, sticky="w")
        opt = ttk.Frame(main)
        opt.grid(row=8, column=0, columnspan=2, sticky="we")
        ttk.Label(opt, text="Check every").grid(row=0, column=0, sticky="w")
        self.interval_var = tk.DoubleVar(value=self.s["interval"])
        ttk.Spinbox(opt, from_=0.5, to=60, increment=0.5, width=6,
                    textvariable=self.interval_var).grid(row=0, column=1, padx=6)
        ttk.Label(opt, text="seconds").grid(row=0, column=2, sticky="w")
        self.sound_var = tk.BooleanVar(value=self.s["sound"])
        self.popup_var = tk.BooleanVar(value=self.s["popup"])
        self.stop_var = tk.BooleanVar(value=self.s["stop_after_alert"])
        self.auto_var = tk.BooleanVar(value=self.s["autostart_watching"])
        self.login_var = tk.BooleanVar(value=self.s["run_at_login"])
        ttk.Checkbutton(opt, text="Play sound", variable=self.sound_var).grid(row=1, column=0, columnspan=3, sticky="w")
        ttk.Checkbutton(opt, text="Show popup", variable=self.popup_var).grid(row=2, column=0, columnspan=3, sticky="w")
        ttk.Checkbutton(opt, text="Stop watching after an alert", variable=self.stop_var).grid(row=3, column=0, columnspan=3, sticky="w")
        ttk.Checkbutton(opt, text="Start watching as soon as the app opens", variable=self.auto_var).grid(row=4, column=0, columnspan=3, sticky="w")
        ttk.Checkbutton(opt, text="Open Screen Watcher when Windows starts", variable=self.login_var,
                        command=self.toggle_login).grid(row=5, column=0, columnspan=3, sticky="w")

        # --- controls
        ctl = ttk.Frame(main)
        ctl.grid(row=9, column=0, columnspan=2, sticky="we", pady=(12, 4))
        self.start_btn = ttk.Button(ctl, text="▶  Start watching", style="Big.TButton", command=self.toggle)
        self.start_btn.pack(side="left")
        ttk.Button(ctl, text="Test alert", command=lambda: self.fire_alert(self.first_word(), test=True)).pack(side="left", padx=8)

        self.status_var = tk.StringVar(value="Idle")
        self.status = tk.Label(main, textvariable=self.status_var, anchor="w", font=("Segoe UI", 10),
                               fg="#374151")
        self.status.grid(row=10, column=0, columnspan=2, sticky="we", pady=(6, 0))

        ttk.Label(main, text="What it reads (helps if it isn't matching):", foreground="#6b7280").grid(
            row=11, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.text_box = tk.Text(main, height=4, width=50, font=("Consolas", 9), wrap="word",
                                bg="#f9fafb", relief="solid", bd=1, state="disabled")
        self.text_box.grid(row=12, column=0, columnspan=2, sticky="we")

        root.protocol("WM_DELETE_WINDOW", self.quit)
        self.refresh_area()
        root.after(150, self.poll)
        if minimized:
            root.iconify()
        if self.s["autostart_watching"] and self.s["region"]:
            root.after(500, self.start)

    # ---- helpers
    def first_word(self):
        w = [x.strip() for x in self.words_var.get().split(",") if x.strip()]
        return w[0] if w else "text"

    def collect(self):
        try:
            interval = max(0.5, float(self.interval_var.get()))
        except Exception:
            interval = 2.0
        self.s.update({
            "words": self.words_var.get(),
            "whole_word": self.whole_var.get(),
            "interval": interval,
            "sound": self.sound_var.get(),
            "popup": self.popup_var.get(),
            "stop_after_alert": self.stop_var.get(),
            "autostart_watching": self.auto_var.get(),
            "run_at_login": self.login_var.get(),
        })
        save_settings(self.s)

    def refresh_area(self):
        r = self.s.get("region")
        if not r:
            self.area_lbl.config(text="")
            return
        self.area_lbl.config(text=f'{r["width"]}×{r["height"]} px at ({r["left"]}, {r["top"]})')
        try:
            with mss.mss() as sct:
                shot = sct.grab(r)
            self.show_preview(Image.frombytes("RGB", shot.size, shot.rgb))
        except Exception:
            pass

    def show_preview(self, img):
        maxw, maxh = 420, 120
        im = img.copy()
        im.thumbnail((maxw, maxh))
        self.preview_img = ImageTk.PhotoImage(im)
        self.preview.config(image=self.preview_img, text="", width=im.width, height=im.height)

    def set_status(self, text, color="#374151"):
        self.status_var.set(text)
        self.status.config(fg=color)

    # ---- actions
    def select_area(self):
        was_running = self.watcher is not None
        if was_running:
            self.stop()
        self.root.withdraw()
        self.root.after(250)  # let the window disappear before the screenshot
        self.root.update()
        try:
            region = pick_region(self.root)
        finally:
            self.root.deiconify()
            self.root.lift()
        if region:
            self.s["region"] = region
            save_settings(self.s)
            self.refresh_area()
            if was_running:
                self.start()

    def toggle_login(self):
        set_run_at_login(self.login_var.get())
        self.collect()

    def toggle(self):
        if self.watcher:
            self.stop()
        else:
            self.start()

    def start(self):
        self.collect()
        if not self.s.get("region"):
            messagebox.showinfo(APP_NAME, "First pick the area of the screen to watch.")
            self.select_area()
            if not self.s.get("region"):
                return
        pattern = build_pattern(self.s["words"], self.s["whole_word"])
        if not pattern:
            messagebox.showinfo(APP_NAME, "Type the word to watch for.")
            return
        self.watcher = Watcher(self.s["region"], pattern, self.s["interval"], self.q)
        self.watcher.start()
        self.start_btn.config(text="■  Stop watching")
        self.set_status(f'Watching for “{self.s["words"]}”…', "#2563eb")

    def stop(self):
        if self.watcher:
            self.watcher.stop_evt.set()
            self.watcher = None
        self.start_btn.config(text="▶  Start watching")
        self.set_status("Idle")

    def fire_alert(self, word, test=False):
        self.collect()
        if self.alert:
            return
        def done():
            self.alert = None
        self.alert = Alert(self.root, word, self.s["sound"], self.s["popup"] or test, done)

    def poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                kind = msg[0]
                if kind == "tick" and self.watcher:
                    _, present, text, img = msg
                    now = datetime.now().strftime("%H:%M:%S")
                    if present:
                        self.set_status(f"✔ Found at {now}  (re-arms when it disappears)", "#16a34a")
                    else:
                        self.set_status(f"Watching… last check {now}: not found", "#2563eb")
                    flat = " | ".join(t.strip() for t in text.splitlines() if t.strip())
                    self.text_box.config(state="normal")
                    self.text_box.delete("1.0", "end")
                    self.text_box.insert("1.0", flat[:600] or "(no text read)")
                    self.text_box.config(state="disabled")
                    self.show_preview(img)
                elif kind == "found" and self.watcher:
                    self.fire_alert(msg[1])
                    if self.s["stop_after_alert"]:
                        self.stop()
                        self.set_status(f'Found “{msg[1]}” at {datetime.now():%H:%M:%S} — stopped.', "#16a34a")
                elif kind == "error":
                    self.set_status(f"Error: {msg[1][:90]}", "#dc2626")
                    with open(LOG_FILE, "a", encoding="utf-8") as f:
                        f.write(f"{datetime.now()} {msg[1]}\n")
        except queue.Empty:
            pass
        self.root.after(150, self.poll)

    def quit(self):
        self.collect()
        self.stop()
        if self.alert:
            self.alert.close()
        self.root.destroy()


def main():
    # single instance
    try:
        ctypes.windll.kernel32.CreateMutexW(None, False, "ScreenWatcherSingleInstance")
        if ctypes.windll.kernel32.GetLastError() == 183:
            ctypes.windll.user32.MessageBoxW(None, "Screen Watcher is already running.", APP_NAME, 0x40)
            return
    except Exception:
        pass
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ScreenWatcher.App")
    except Exception:
        pass
    root = tk.Tk()
    App(root, minimized="--minimized" in sys.argv)
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now()}\n{traceback.format_exc()}\n")
        try:
            ctypes.windll.user32.MessageBoxW(None, f"Screen Watcher crashed. Details saved to:\n{LOG_FILE}",
                                             APP_NAME, 0x10)
        except Exception:
            pass
