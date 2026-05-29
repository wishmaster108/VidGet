#!/usr/bin/env python3
"""VidGet - Universal Video Downloader"""

import customtkinter as ctk
from tkinter import filedialog, messagebox
import threading
import sys
import os
import json
import re
import time
from pathlib import Path
from datetime import datetime
import queue

import yt_dlp

APP_NAME  = "VidGet"
APP_VER   = "1.2.0"
CFG_DIR   = Path.home() / ".vidget"
CFG_FILE  = CFG_DIR / "settings.json"
HIST_FILE = CFG_DIR / "history.json"

SUBTITLE_LANGS = ["en","hi","es","fr","de","ja","ko",
                  "zh-Hans","zh-Hant","ar","pt","ru","it","tr","id"]


# ── ffmpeg (auto-detect, never subprocess) ─────────────────────────────────────
def _find_ffmpeg() -> str:
    import shutil
    if shutil.which("ffmpeg"):
        return "ffmpeg"
    try:
        import imageio_ffmpeg
        p = imageio_ffmpeg.get_ffmpeg_exe()
        if p and Path(p).exists():
            return p
    except Exception:
        pass
    return ""

def _find_ffprobe() -> str:
    """ffprobe is needed for thumbnail embedding. imageio_ffmpeg only has ffmpeg."""
    import shutil
    if shutil.which("ffprobe"):
        return "ffprobe"
    # Try same directory as ffmpeg (system install)
    ff = _find_ffmpeg()
    if ff and ff != "ffmpeg":
        probe = Path(ff).parent / "ffprobe.exe"
        if probe.exists():
            return str(probe)
    return ""

FFMPEG  = _find_ffmpeg()
FFPROBE = _find_ffprobe()   # empty = thumbnail embed disabled


# ── settings ───────────────────────────────────────────────────────────────────
def _mk():
    CFG_DIR.mkdir(parents=True, exist_ok=True)

def load_cfg() -> dict:
    _mk()
    d = {
        "download_path": str(Path.home() / "Downloads"),
        "quality":       "Best (Auto)",
        "subtitles":     False,
        "subtitle_lang": "en",
        "embed_thumbnail": False,   # needs ffprobe; off by default
        "embed_metadata":  True,
        "concurrent":      3,
        "theme":           "dark",
        "ffmpeg_path":     FFMPEG,
    }
    if CFG_FILE.exists():
        try:
            d.update(json.loads(CFG_FILE.read_text("utf-8")))
        except Exception:
            pass
    if FFMPEG and not d.get("ffmpeg_path"):
        d["ffmpeg_path"] = FFMPEG
    return d

def save_cfg(s: dict):
    _mk()
    CFG_FILE.write_text(json.dumps(s, indent=2), "utf-8")


# ── history ────────────────────────────────────────────────────────────────────
def load_hist() -> list:
    _mk()
    if HIST_FILE.exists():
        try:
            return json.loads(HIST_FILE.read_text("utf-8"))
        except Exception:
            pass
    return []

def save_hist(h: list):
    _mk()
    HIST_FILE.write_text(json.dumps(h[-500:], indent=2), "utf-8")

def push_hist(e: dict):
    h = load_hist(); h.append(e); save_hist(h)


# ── utils ──────────────────────────────────────────────────────────────────────
def fmt_size(mb: float) -> str:
    if mb <= 0: return ""
    return f"~{mb:.0f} MB" if mb >= 1 else f"~{int(mb*1024)} KB"

def fmt_dur(sec) -> str:
    if not sec: return ""
    s = int(sec); h,m,ss = s//3600,(s%3600)//60,s%60
    return f"{h}:{m:02d}:{ss:02d}" if h else f"{m}:{ss:02d}"

def vtt_to_txt(vtt: str) -> str:
    out, prev = [], ""
    for ln in vtt.splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("WEBVTT") or "-->" in ln or ln.isdigit():
            continue
        ln = re.sub(r"<[^>]+>", "", ln).strip()
        if ln and ln != prev:
            out.append(ln)
        prev = ln
    return "\n".join(out)


# ── yt_dlp opts builder (NO subprocess, pure API) ─────────────────────────────
def _sanitize(title: str) -> str:
    """Remove chars not allowed in filenames."""
    t = re.sub(r'[<>:"/\\|?*\n\r\t]', ' ', title)
    t = re.sub(r'\s+', ' ', t).strip()
    return t[:100] or "video"

def _unique_outtmpl(out_dir: str, title: str) -> str:
    """Return outtmpl with (n) suffix if file already exists."""
    import glob
    clean = _sanitize(title)
    # Check if any file with this title already exists (any extension)
    if not glob.glob(os.path.join(out_dir, f"{glob.escape(clean)}.*")):
        return os.path.join(out_dir, f"{clean}.%(ext)s")
    i = 1
    while glob.glob(os.path.join(out_dir, f"{glob.escape(clean)} ({i}).*")):
        i += 1
    return os.path.join(out_dir, f"{clean} ({i}).%(ext)s")


def _opts(cfg: dict, out_dir: str, fmt_h=None, hooks=None, outtmpl=None) -> dict:
    ffmpeg = cfg.get("ffmpeg_path", FFMPEG)

    if fmt_h == 0:          # audio only
        fmt = "bestaudio/best"
        pp  = [{"key": "FFmpegExtractAudio",
                "preferredcodec": "mp3", "preferredquality": "0"}]
    elif fmt_h:             # specific height
        fmt = (f"bestvideo[height<={fmt_h}][ext=mp4]+bestaudio[ext=m4a]/"
               f"bestvideo[height<={fmt_h}]+bestaudio/best[height<={fmt_h}]")
        pp  = []
    else:                   # auto best — vcodec!=none excludes photo/thumbnail formats
        fmt = ("bestvideo[ext=mp4][vcodec!=none]+bestaudio[ext=m4a]/"
               "bestvideo[vcodec!=none]+bestaudio/"
               "best[ext=mp4][vcodec!=none]/best[vcodec!=none]")
        pp  = []

    o = {
        "format":              fmt,
        "outtmpl":             outtmpl or os.path.join(out_dir, "%(title).100s.%(ext)s"),
        "merge_output_format": "mp4",
        "quiet":               True,
        "no_warnings":         True,
        "writethumbnail":      False,   # NEVER save thumbnail as separate file
        "postprocessors":      pp,
        "progress_hooks":      hooks or [],
    }

    if ffmpeg:
        o["ffmpeg_location"] = ffmpeg

    # Thumbnail embedding needs ffprobe — only enable if available
    if cfg.get("embed_thumbnail") and FFPROBE:
        o["writethumbnail"] = True
        o["postprocessors"].append(
            {"key": "EmbedThumbnail", "already_have_thumbnail": False})

    if cfg.get("embed_metadata") and ffmpeg:
        o["postprocessors"].append({"key": "FFmpegMetadata"})

    if cfg.get("subtitles"):
        lang = cfg.get("subtitle_lang", "en")
        o.update({
            "writesubtitles":    True,
            "writeautomaticsub": True,
            "subtitleslangs":    [lang, "en"],
            "subtitlesformat":   "srt/vtt/best",
        })
        if ffmpeg:
            o["postprocessors"].append({"key": "FFmpegEmbedSubtitle"})
    return o


# ── info fetch (yt_dlp API, no subprocess) ─────────────────────────────────────
def fetch_info(url: str, callback):
    def _r():
        try:
            with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
                info = ydl.extract_info(url, download=False)
            callback(info, None)
        except Exception as e:
            callback(None, str(e)[:200])
    threading.Thread(target=_r, daemon=True).start()


def parse_formats(info: dict) -> list:
    fmts = info.get("formats", [])
    if not fmts:
        return [{"label": "Best (Auto)", "height": None},
                {"label": "Audio Only (MP3)", "height": 0}]
    seen, out = set(), []
    for f in sorted(fmts, key=lambda x: x.get("height") or 0, reverse=True):
        if f.get("vcodec", "none") == "none": continue
        h   = f.get("height") or 0
        fps = f.get("fps") or 0
        mb  = (f.get("filesize") or f.get("filesize_approx") or 0) / 1048576
        if not h or h in seen: continue
        seen.add(h)
        lbl = f"{h}p"
        if fps > 31: lbl += f" {int(round(fps))}fps"
        sz = fmt_size(mb)
        if sz: lbl += f"  ({sz})"
        out.append({"label": lbl, "height": h, "size_mb": mb})
    out.append({"label": "Audio Only (MP3)", "height": 0, "size_mb": 0})
    return out


# ── transcript (yt_dlp API, no subprocess) ─────────────────────────────────────
def dl_transcript(url: str, lang: str, out_dir: str, ffmpeg: str, cb):
    def _r():
        try:
            os.makedirs(out_dir, exist_ok=True)
            tmp = CFG_DIR / "tr_tmp"; tmp.mkdir(exist_ok=True)
            o = {
                "quiet": True, "no_warnings": True,
                "writesubtitles": True, "writeautomaticsub": True,
                "subtitleslangs": [lang, "en"],
                "subtitlesformat": "vtt/srt/best",
                "skip_download": True,
                "outtmpl": str(tmp / "%(title)s.%(ext)s"),
            }
            if ffmpeg: o["ffmpeg_location"] = ffmpeg
            with yt_dlp.YoutubeDL(o) as ydl:
                ydl.download([url])
            subs = list(tmp.glob("*.vtt")) + list(tmp.glob("*.srt"))
            if not subs:
                cb(False, "No captions found for this video."); return
            for f in subs:
                raw = f.read_text("utf-8", errors="replace")
                txt = vtt_to_txt(raw) if f.suffix == ".vtt" else raw
                stem = re.sub(r"\.(en|hi|es|fr|de|ja|ko|zh.*|ar|pt|ru|it|tr|id)$",
                              "", f.stem)
                (Path(out_dir) / f"{stem}_transcript.txt").write_text(txt, "utf-8")
                f.unlink()
            cb(True, f"Saved to:\n{out_dir}")
        except Exception as e:
            cb(False, str(e)[:200])
    threading.Thread(target=_r, daemon=True).start()


# ══════════════════════════════════════════════════════════════════════════════
# Download engine  ← pure yt_dlp API, ZERO subprocess
# ══════════════════════════════════════════════════════════════════════════════

class _Cancel(Exception):
    pass


class DLItem:
    def __init__(self, url, cfg, iid, fmt_h=None):
        self.url       = url
        self.cfg       = cfg
        self.iid       = iid
        self.fmt_h     = fmt_h
        self.title     = url
        self.status    = "queued"
        self.progress  = 0.0
        self.speed     = ""
        self.eta       = ""
        self.error       = ""
        self._cancel     = False
        self._downloaded = False   # True once a file finishes downloading

    def cancel(self): self._cancel = True


class DLManager:
    def __init__(self, cfg_fn, on_upd):
        self._cfg   = cfg_fn
        self._upd   = on_upd
        self._items : dict[int, DLItem] = {}
        self._q     = queue.Queue()
        self._nxt   = 1
        self._act   = 0
        self._lock  = threading.Lock()
        threading.Thread(target=self._dispatch, daemon=True).start()

    def add(self, url, out=None, fmt_h=None) -> DLItem:
        c = dict(self._cfg())
        if out: c["download_path"] = out
        it = DLItem(url.strip(), c, self._nxt, fmt_h)
        self._nxt += 1
        self._items[it.iid] = it
        self._q.put(it)
        self._upd(it)
        return it

    def add_many(self, urls, out=None, fmt_h=None):
        return [self.add(u, out, fmt_h) for u in urls if u.strip()]

    def cancel(self, iid):
        it = self._items.get(iid)
        if it:
            it.cancel()
            if it.status == "queued":
                it.status = "cancelled"; self._upd(it)

    def all(self): return list(self._items.values())

    def _dispatch(self):
        while True:
            it = self._q.get()
            if it._cancel: continue
            while True:
                with self._lock:
                    if self._act < self._cfg().get("concurrent", 3):
                        self._act += 1; break
                time.sleep(0.3)
            threading.Thread(target=self._run, args=(it,), daemon=True).start()

    def _run(self, it: DLItem):
        try:
            if it._cancel:
                it.status = "cancelled"; self._upd(it); return

            it.status = "downloading"; self._upd(it)

            out = it.cfg.get("download_path", str(Path.home() / "Downloads"))
            os.makedirs(out, exist_ok=True)

            # progress hook — runs inside yt_dlp, same thread, no subprocess
            def hook(d):
                if it._cancel:
                    raise _Cancel()
                if d["status"] == "downloading":
                    tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                    dl  = d.get("downloaded_bytes") or 0
                    if tot > 0: it.progress = dl / tot
                    spd = (d.get("_speed_str") or "").strip()
                    eta = (d.get("_eta_str")   or "").strip()
                    if spd and "Unknown" not in spd: it.speed = spd
                    if eta and "Unknown" not in eta: it.eta   = eta
                    self._upd(it)
                elif d["status"] == "finished":
                    it.progress    = 1.0
                    it._downloaded = True   # file exists on disk
                    fn = d.get("filename") or ""
                    if fn and it.title == it.url:
                        it.title = Path(fn).stem[:80]
                    self._upd(it)

            # fetch info first: get title + detect playlist
            custom_outtmpl = None
            try:
                with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
                    info = ydl.extract_info(it.url, download=False)
                    if info:
                        is_playlist = info.get("_type") == "playlist"

                        if is_playlist:
                            # Playlist: numbered by index, each video gets its own title
                            custom_outtmpl = os.path.join(
                                out, "%(playlist_index)02d - %(title).80s.%(ext)s")
                            first = (info.get("entries") or [{}])[0]
                            t = (first.get("title") or info.get("title") or "").strip()
                        else:
                            # Single video — compute unique filename with (n) if needed
                            t = (info.get("title") or info.get("id") or "video").strip()
                            custom_outtmpl = _unique_outtmpl(out, t)

                        if t:
                            it.title = t[:80]; self._upd(it)
            except Exception:
                pass

            if it._cancel: raise _Cancel()

            # actual download — API, no subprocess
            with yt_dlp.YoutubeDL(_opts(it.cfg, out, it.fmt_h, [hook],
                                        outtmpl=custom_outtmpl)) as ydl:
                ydl.download([it.url])

            it.status = "completed"; it.progress = 1.0
            push_hist({"url": it.url, "title": it.title,
                       "date": datetime.now().isoformat()})

        except _Cancel:
            it.status = "cancelled"
        except Exception as exc:
            msg = str(exc)
            if it._cancel or "cancel" in msg.lower():
                it.status = "cancelled"
            elif it._downloaded:
                # Video file already on disk — post-processing warning, treat as success
                it.status   = "completed"
                it.progress = 1.0
                push_hist({"url": it.url, "title": it.title,
                           "date": datetime.now().isoformat()})
            else:
                it.status = "failed"
                it.error  = msg[:120]
        finally:
            with self._lock: self._act = max(0, self._act - 1)
            self._upd(it)


# ══════════════════════════════════════════════════════════════════════════════
# UI
# ══════════════════════════════════════════════════════════════════════════════

SC = {"queued":"#5C6BC0","downloading":"#29B6F6",
      "completed":"#66BB6A","failed":"#EF5350","cancelled":"#78909C"}


class Card(ctk.CTkFrame):
    def __init__(self, master, it: DLItem, on_cancel, on_retry, **kw):
        super().__init__(master, corner_radius=10, **kw)
        self.it = it; self.on_cancel = on_cancel; self.on_retry = on_retry
        self._build()

    def _build(self):
        self.columnconfigure(0, weight=1)
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=12, pady=(10,2))
        top.columnconfigure(0, weight=1)
        self._t = ctk.CTkLabel(top, text=self._sh(self.it.title,65),
                                anchor="w", font=ctk.CTkFont(size=13,weight="bold"))
        self._t.grid(row=0, column=0, sticky="w")
        self._s = ctk.CTkLabel(top, text=self.it.status.upper(),
                                font=ctk.CTkFont(size=10,weight="bold"),
                                text_color=SC.get(self.it.status,"#888"))
        self._s.grid(row=0, column=1, padx=(8,0))
        self._bar = ctk.CTkProgressBar(self, height=6, corner_radius=3)
        self._bar.set(self.it.progress)
        self._bar.grid(row=1, column=0, sticky="ew", padx=12, pady=3)
        bot = ctk.CTkFrame(self, fg_color="transparent")
        bot.grid(row=2, column=0, sticky="ew", padx=12, pady=(2,10))
        bot.columnconfigure(0, weight=1)
        self._i = ctk.CTkLabel(bot, text=self._inf(), anchor="w",
                                font=ctk.CTkFont(size=11), text_color="#888")
        self._i.grid(row=0, column=0, sticky="w")
        self._bf = ctk.CTkFrame(bot, fg_color="transparent")
        self._bf.grid(row=0, column=1)
        self._btns()

    def _btns(self):
        for w in self._bf.winfo_children(): w.destroy()
        if self.it.status in ("queued","downloading"):
            ctk.CTkButton(self._bf, text="Cancel", width=72, height=26,
                          fg_color="#EF5350", hover_color="#C62828",
                          font=ctk.CTkFont(size=11),
                          command=lambda: self.on_cancel(self.it.iid)
                          ).pack(side="left", padx=2)
        if self.it.status == "failed":
            ctk.CTkButton(self._bf, text="Retry", width=72, height=26,
                          font=ctk.CTkFont(size=11),
                          command=lambda: self.on_retry(self.it)
                          ).pack(side="left", padx=2)

    def refresh(self):
        self._t.configure(text=self._sh(self.it.title,65))
        self._s.configure(text=self.it.status.upper(),
                          text_color=SC.get(self.it.status,"#888"))
        self._bar.set(self.it.progress)
        self._i.configure(text=self._inf())
        self._btns()

    def _sh(self,t,n): return (t[:n]+"…") if len(t)>n else t
    def _inf(self):
        s = self.it.status
        if s=="downloading":
            p=[f"{self.it.progress*100:.1f}%"]
            if self.it.speed: p.append(self.it.speed)
            if self.it.eta:   p.append(f"ETA {self.it.eta}")
            return "  ".join(p)
        if s=="failed":    return f"✗  {self.it.error[:70]}"
        if s=="completed": return "✓  Download complete"
        if s=="cancelled": return "⊘  Cancelled"
        return self._sh(self.it.url,70)


# ══════════════════════════════════════════════════════════════════════════════
# App window
# ══════════════════════════════════════════════════════════════════════════════

class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.cfg = load_cfg()
        ctk.set_appearance_mode(self.cfg.get("theme","dark"))
        ctk.set_default_color_theme("blue")
        self.title(f"{APP_NAME}  v{APP_VER}")
        self.geometry("960x680"); self.minsize(800,540)
        self.protocol("WM_DELETE_WINDOW", self._quit)

        self._cards : dict[int, Card] = {}
        self._uq    = queue.Queue()
        self._fetched: list[dict] = []
        self._fetching = False

        self.mgr = DLManager(lambda: self.cfg, self._enq)
        self._build()
        self._poll()

    def _quit(self):
        for it in self.mgr.all(): it.cancel()
        self.after(200, self.destroy)

    # ── layout ────────────────────────────────────────────────────────────────

    def _build(self):
        self.columnconfigure(1, weight=1); self.rowconfigure(0, weight=1)
        sb = ctk.CTkFrame(self, width=190, corner_radius=0)
        sb.grid(row=0, column=0, sticky="ns"); sb.rowconfigure(99, weight=1)
        self._sb(sb)
        self._c = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        self._c.grid(row=0, column=1, sticky="nsew")
        self._c.columnconfigure(0, weight=1); self._c.rowconfigure(0, weight=1)
        self._pg = {
            "dl":   self._pg_dl(),
            "bt":   self._pg_batch(),
            "tr":   self._pg_tr(),
            "q":    self._pg_q(),
            "hist": self._pg_hist(),
            "cfg":  self._pg_cfg(),
        }
        self._show("dl")

    def _sb(self, p):
        ctk.CTkLabel(p, text="⬇  VidGet",
                     font=ctk.CTkFont(size=20,weight="bold"),
                     text_color="#42A5F5").grid(row=0,column=0,padx=20,pady=(28,4))
        ctk.CTkLabel(p, text=f"v{APP_VER}  •  Free",
                     font=ctk.CTkFont(size=10),text_color="#555"
                     ).grid(row=1,column=0,padx=16,pady=(0,22))
        nav=[("dl","⬇   Download"),("bt","📋  Batch"),("tr","📝  Transcript"),
             ("q","⏳  Queue"),("hist","🕘  History"),("cfg","⚙   Settings")]
        for i,(k,l) in enumerate(nav,2):
            ctk.CTkButton(p,text=l,anchor="w",height=42,
                          font=ctk.CTkFont(size=12),fg_color="transparent",
                          hover_color=("#2e2e2e" if ctk.get_appearance_mode()=="Dark" else "#e6e6e6"),
                          command=lambda k=k:self._show(k)
                          ).grid(row=i,column=0,padx=10,pady=2,sticky="ew")
        p.rowconfigure(99,weight=1)
        ctk.CTkButton(p,text="☾  Toggle Theme",height=32,
                      font=ctk.CTkFont(size=11),fg_color="transparent",border_width=1,
                      command=self._theme
                      ).grid(row=100,column=0,padx=12,pady=(0,14),sticky="ew")

    def _show(self, k):
        for pg in self._pg.values(): pg.grid_remove()
        self._pg[k].grid(row=0,column=0,sticky="nsew")
        if k=="hist": self._lhist()

    # ── download page ─────────────────────────────────────────────────────────

    def _pg_dl(self):
        pg = ctk.CTkFrame(self._c, fg_color="transparent")
        pg.columnconfigure(0,weight=1)

        ctk.CTkLabel(pg,text="Download  Single / Playlist",
                     font=ctk.CTkFont(size=22,weight="bold")
                     ).grid(row=0,column=0,sticky="w",padx=24,pady=(22,2))
        ctk.CTkLabel(pg,text="Paste URL → Fetch Quality → Download.  "
                     "YouTube, Instagram, Facebook, TikTok, Twitter/X, Pinterest & 1000+ sites.",
                     font=ctk.CTkFont(size=11),text_color="#888",wraplength=640,justify="left"
                     ).grid(row=1,column=0,sticky="w",padx=24,pady=(0,12))

        ur=ctk.CTkFrame(pg,fg_color="transparent")
        ur.grid(row=2,column=0,sticky="ew",padx=24,pady=(0,8))
        ur.columnconfigure(0,weight=1)
        self._url=ctk.CTkEntry(ur,placeholder_text="Paste URL…",
                                font=ctk.CTkFont(size=13),height=40)
        self._url.grid(row=0,column=0,sticky="ew",padx=(0,10))
        self._fbtn=ctk.CTkButton(ur,text="Fetch Quality",width=120,height=40,
                                  fg_color="#26A69A",hover_color="#00796B",
                                  font=ctk.CTkFont(size=12),command=self._fetch)
        self._fbtn.grid(row=0,column=1)

        dark=ctk.get_appearance_mode()=="Dark"
        self._icard=ctk.CTkFrame(pg,corner_radius=10,
                                  fg_color=("#2b2b2b" if dark else "#f0f0f0"))
        self._icard.columnconfigure(0,weight=1)
        self._ivt=ctk.CTkLabel(self._icard,text="",anchor="w",
                                font=ctk.CTkFont(size=13,weight="bold"))
        self._ivd=ctk.CTkLabel(self._icard,text="",anchor="w",
                                font=ctk.CTkFont(size=11),text_color="#888")
        self._ivt.grid(row=0,column=0,sticky="w",padx=14,pady=(10,2))
        self._ivd.grid(row=1,column=0,sticky="w",padx=14,pady=(0,10))

        qr=ctk.CTkFrame(pg,fg_color="transparent")
        qr.grid(row=4,column=0,sticky="ew",padx=24,pady=(0,10))
        ctk.CTkLabel(qr,text="Quality:",font=ctk.CTkFont(size=12)).pack(side="left",padx=(0,8))
        self._qv=ctk.StringVar(value="Best (Auto)")
        self._qm=ctk.CTkOptionMenu(qr,variable=self._qv,
                                    values=["Best (Auto)","Audio Only (MP3)"],width=280)
        self._qm.pack(side="left",padx=(0,14))
        self._szl=ctk.CTkLabel(qr,text="",font=ctk.CTkFont(size=11),text_color="#888")
        self._szl.pack(side="left")

        op=ctk.CTkFrame(pg,fg_color="transparent")
        op.grid(row=5,column=0,sticky="w",padx=24,pady=(0,10))
        self._sv=ctk.BooleanVar(value=self.cfg.get("subtitles",False))
        self._sl=ctk.StringVar(value=self.cfg.get("subtitle_lang","en"))
        ctk.CTkCheckBox(op,text="Subtitles",variable=self._sv).pack(side="left",padx=(0,10))
        ctk.CTkLabel(op,text="Lang:",font=ctk.CTkFont(size=12)).pack(side="left",padx=(0,6))
        ctk.CTkOptionMenu(op,variable=self._sl,values=SUBTITLE_LANGS,width=90).pack(side="left")

        pr=ctk.CTkFrame(pg,fg_color="transparent")
        pr.grid(row=6,column=0,sticky="ew",padx=24,pady=(0,14))
        pr.columnconfigure(1,weight=1)
        ctk.CTkLabel(pr,text="Save to:",font=ctk.CTkFont(size=12)).grid(row=0,column=0,padx=(0,10))
        self._sp=ctk.StringVar(value=self.cfg.get("download_path",str(Path.home()/"Downloads")))
        ctk.CTkEntry(pr,textvariable=self._sp).grid(row=0,column=1,sticky="ew")
        ctk.CTkButton(pr,text="Browse",width=80,
                      command=lambda:self._br(self._sp)
                      ).grid(row=0,column=2,padx=(8,0))

        ctk.CTkButton(pg,text="⬇   Download",height=46,
                      font=ctk.CTkFont(size=15,weight="bold"),
                      fg_color="#1976D2",hover_color="#1565C0",
                      command=self._dl).grid(row=7,column=0,padx=24,pady=(0,8),sticky="ew")
        self._dmsg=ctk.CTkLabel(pg,text="",font=ctk.CTkFont(size=11),text_color="#66BB6A")
        self._dmsg.grid(row=8,column=0,padx=24)
        return pg

    def _fetch(self):
        url=self._url.get().strip()
        if not url or self._fetching: return
        self._fetching=True
        self._fbtn.configure(text="Fetching…",state="disabled")
        self._qm.configure(values=["Fetching…"]); self._qv.set("Fetching…")
        self._szl.configure(text="")

        def done(info,err):
            self._fetching=False
            if err or not info:
                self.after(0,lambda:(
                    self._fbtn.configure(text="Fetch Quality",state="normal"),
                    self._qm.configure(values=["Best (Auto)","Audio Only (MP3)"]),
                    self._qv.set("Best (Auto)"),
                    messagebox.showerror("Fetch Error", err or "Unknown error")
                ))
                return
            self.after(0,lambda:self._fetch_ok(info))
        fetch_info(url,done)

    def _fetch_ok(self,info):
        self._fbtn.configure(text="Fetch Quality",state="normal")
        self._fetched=parse_formats(info)
        labels=[f["label"] for f in self._fetched]
        self._qm.configure(values=labels); self._qv.set(labels[0])
        t=(info.get("title") or "")[:80]
        meta="  •  ".join(filter(None,[fmt_dur(info.get("duration")),
                                        info.get("uploader","")]))
        self._ivt.configure(text=t); self._ivd.configure(text=meta)
        self._icard.grid(row=3,column=0,sticky="ew",padx=24,pady=(0,10))
        self._upd_sz(labels[0])
        self._qv.trace_add("write",lambda *_:self._upd_sz(self._qv.get()))

    def _upd_sz(self,lbl):
        for f in self._fetched:
            if f["label"]==lbl:
                sz=fmt_size(f.get("size_mb",0))
                self._szl.configure(text=f"Est. size: {sz}" if sz else "")
                return
        self._szl.configure(text="")

    def _dl(self):
        url=self._url.get().strip()
        if not url: return
        out=self._sp.get()
        self.cfg.update({"download_path":out,"subtitles":self._sv.get(),
                         "subtitle_lang":self._sl.get()})
        save_cfg(self.cfg)
        fh=None; sel=self._qv.get()
        for f in self._fetched:
            if f["label"]==sel: fh=f.get("height"); break
        if not self._fetched and "Audio" in sel: fh=0
        self.mgr.add(url,out=out,fmt_h=fh)
        self._dmsg.configure(text="✓ Added to queue")
        self._show("q")

    # ── batch ─────────────────────────────────────────────────────────────────

    def _pg_batch(self):
        pg=ctk.CTkFrame(self._c,fg_color="transparent")
        pg.columnconfigure(0,weight=1); pg.rowconfigure(3,weight=1)
        ctk.CTkLabel(pg,text="Batch Download",
                     font=ctk.CTkFont(size=22,weight="bold")
                     ).grid(row=0,column=0,sticky="w",padx=24,pady=(22,2))
        ctk.CTkLabel(pg,text="One URL per line. Playlists supported.",
                     font=ctk.CTkFont(size=11),text_color="#888"
                     ).grid(row=1,column=0,sticky="w",padx=24,pady=(0,8))
        op=ctk.CTkFrame(pg,fg_color="transparent")
        op.grid(row=2,column=0,sticky="ew",padx=24,pady=(0,8))
        ctk.CTkLabel(op,text="Quality:",font=ctk.CTkFont(size=12)).pack(side="left",padx=(0,8))
        self._bq=ctk.StringVar(value="Best (Auto)")
        ctk.CTkOptionMenu(op,variable=self._bq,
                          values=["Best (Auto)","1080p","720p","480p","360p","Audio Only (MP3)"],
                          width=200).pack(side="left",padx=(0,14))
        self._bs=ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(op,text="Subtitles",variable=self._bs).pack(side="left")
        self._btxt=ctk.CTkTextbox(pg,font=ctk.CTkFont(size=12))
        self._btxt.grid(row=3,column=0,sticky="nsew",padx=24,pady=(0,10))
        bot=ctk.CTkFrame(pg,fg_color="transparent")
        bot.grid(row=4,column=0,sticky="ew",padx=24,pady=(0,14))
        bot.columnconfigure(1,weight=1)
        ctk.CTkLabel(bot,text="Save to:",font=ctk.CTkFont(size=12)).grid(row=0,column=0,padx=(0,10))
        self._bp=ctk.StringVar(value=self.cfg.get("download_path",str(Path.home()/"Downloads")))
        ctk.CTkEntry(bot,textvariable=self._bp).grid(row=0,column=1,sticky="ew")
        ctk.CTkButton(bot,text="Browse",width=80,
                      command=lambda:self._br(self._bp)
                      ).grid(row=0,column=2,padx=(8,0))
        ctk.CTkButton(pg,text="⬇   Download All",height=46,
                      font=ctk.CTkFont(size=15,weight="bold"),
                      fg_color="#1976D2",hover_color="#1565C0",
                      command=self._bdl).grid(row=5,column=0,padx=24,pady=(0,8),sticky="ew")
        self._bmsg=ctk.CTkLabel(pg,text="",font=ctk.CTkFont(size=11),text_color="#66BB6A")
        self._bmsg.grid(row=6,column=0,padx=24)
        return pg

    def _bdl(self):
        urls=[u.strip() for u in self._btxt.get("0.0","end").splitlines() if u.strip()]
        if not urls: return
        hm={"Best (Auto)":None,"1080p":1080,"720p":720,"480p":480,"360p":360,"Audio Only (MP3)":0}
        fh=hm.get(self._bq.get()); out=self._bp.get()
        self.cfg.update({"download_path":out,"subtitles":self._bs.get()})
        save_cfg(self.cfg)
        self.mgr.add_many(urls,out=out,fmt_h=fh)
        self._bmsg.configure(text=f"✓ {len(urls)} URLs added")
        self._btxt.delete("0.0","end"); self._show("q")

    # ── transcript ────────────────────────────────────────────────────────────

    def _pg_tr(self):
        pg=ctk.CTkFrame(self._c,fg_color="transparent")
        pg.columnconfigure(0,weight=1)
        ctk.CTkLabel(pg,text="Download Transcript  (YouTube)",
                     font=ctk.CTkFont(size=22,weight="bold")
                     ).grid(row=0,column=0,sticky="w",padx=24,pady=(22,2))
        ctk.CTkLabel(pg,text="Downloads auto-captions as a clean .txt file from any YouTube video.",
                     font=ctk.CTkFont(size=11),text_color="#888"
                     ).grid(row=1,column=0,sticky="w",padx=24,pady=(0,16))
        ctk.CTkLabel(pg,text="YouTube URL:",font=ctk.CTkFont(size=12,weight="bold")
                     ).grid(row=2,column=0,sticky="w",padx=24,pady=(0,4))
        self._turl=ctk.CTkEntry(pg,placeholder_text="https://youtube.com/watch?v=…",
                                 font=ctk.CTkFont(size=13),height=40)
        self._turl.grid(row=3,column=0,sticky="ew",padx=24,pady=(0,12))
        lr=ctk.CTkFrame(pg,fg_color="transparent")
        lr.grid(row=4,column=0,sticky="w",padx=24,pady=(0,12))
        ctk.CTkLabel(lr,text="Language:",font=ctk.CTkFont(size=12)).pack(side="left",padx=(0,8))
        self._tl=ctk.StringVar(value="en")
        ctk.CTkOptionMenu(lr,variable=self._tl,values=SUBTITLE_LANGS,width=100).pack(side="left")
        pr=ctk.CTkFrame(pg,fg_color="transparent")
        pr.grid(row=5,column=0,sticky="ew",padx=24,pady=(0,14))
        pr.columnconfigure(1,weight=1)
        ctk.CTkLabel(pr,text="Save to:",font=ctk.CTkFont(size=12)).grid(row=0,column=0,padx=(0,10))
        self._tp=ctk.StringVar(value=self.cfg.get("download_path",str(Path.home()/"Downloads")))
        ctk.CTkEntry(pr,textvariable=self._tp).grid(row=0,column=1,sticky="ew")
        ctk.CTkButton(pr,text="Browse",width=80,
                      command=lambda:self._br(self._tp)).grid(row=0,column=2,padx=(8,0))
        self._tbtn=ctk.CTkButton(pg,text="📝  Download Transcript",height=46,
                                  font=ctk.CTkFont(size=15,weight="bold"),
                                  fg_color="#7B1FA2",hover_color="#6A1B9A",
                                  command=self._do_tr)
        self._tbtn.grid(row=6,column=0,padx=24,pady=(0,8),sticky="ew")
        self._tmsg=ctk.CTkLabel(pg,text="",font=ctk.CTkFont(size=11),
                                 text_color="#66BB6A",wraplength=600,justify="left")
        self._tmsg.grid(row=7,column=0,padx=24,pady=(0,6))
        return pg

    def _do_tr(self):
        url=self._turl.get().strip()
        if not url: return
        self._tbtn.configure(text="Working…",state="disabled")
        self._tmsg.configure(text="Fetching…",text_color="#29B6F6")
        dl_transcript(url,self._tl.get(),self._tp.get(),
                      self.cfg.get("ffmpeg_path",FFMPEG),
                      lambda ok,msg:self.after(0,lambda:self._tr_done(ok,msg)))

    def _tr_done(self,ok,msg):
        self._tbtn.configure(text="📝  Download Transcript",state="normal")
        self._tmsg.configure(text=msg,text_color="#66BB6A" if ok else "#EF5350")

    # ── queue ─────────────────────────────────────────────────────────────────

    def _pg_q(self):
        pg=ctk.CTkFrame(self._c,fg_color="transparent")
        pg.columnconfigure(0,weight=1); pg.rowconfigure(2,weight=1)
        hdr=ctk.CTkFrame(pg,fg_color="transparent")
        hdr.grid(row=0,column=0,sticky="ew",padx=24,pady=(22,4))
        hdr.columnconfigure(0,weight=1)
        ctk.CTkLabel(hdr,text="Queue",font=ctk.CTkFont(size=22,weight="bold")
                     ).grid(row=0,column=0,sticky="w")
        ctk.CTkButton(hdr,text="Open Folder",width=108,height=32,
                      fg_color="transparent",border_width=1,font=ctk.CTkFont(size=11),
                      command=self._open_folder).grid(row=0,column=1,padx=(0,8))
        ctk.CTkButton(hdr,text="Clear Finished",width=108,height=32,
                      fg_color="transparent",border_width=1,font=ctk.CTkFont(size=11),
                      command=self._clr_done).grid(row=0,column=2)
        ctk.CTkLabel(pg,text="Live progress for all downloads.",
                     font=ctk.CTkFont(size=11),text_color="#888"
                     ).grid(row=1,column=0,sticky="w",padx=24,pady=(0,6))
        self._scr=ctk.CTkScrollableFrame(pg,fg_color="transparent")
        self._scr.grid(row=2,column=0,sticky="nsew",padx=16,pady=(0,16))
        self._scr.columnconfigure(0,weight=1)
        self._emp=ctk.CTkLabel(self._scr,
                                text="No downloads yet.\nPaste a URL in Download tab.",
                                font=ctk.CTkFont(size=13),text_color="#555")
        self._emp.grid(row=0,column=0,pady=60)
        return pg

    def _open_folder(self):
        p=self.cfg.get("download_path",str(Path.home()/"Downloads"))
        if sys.platform=="win32": os.startfile(p)
        else: __import__("subprocess").Popen(["xdg-open",p])

    def _clr_done(self):
        done=[i for i,c in self._cards.items()
              if c.it.status in ("completed","failed","cancelled")]
        for i in done: self._cards[i].destroy(); del self._cards[i]
        if not self._cards: self._emp.grid()

    # ── history ───────────────────────────────────────────────────────────────

    def _pg_hist(self):
        pg=ctk.CTkFrame(self._c,fg_color="transparent")
        pg.columnconfigure(0,weight=1); pg.rowconfigure(2,weight=1)
        hdr=ctk.CTkFrame(pg,fg_color="transparent")
        hdr.grid(row=0,column=0,sticky="ew",padx=24,pady=(22,4))
        hdr.columnconfigure(0,weight=1)
        ctk.CTkLabel(hdr,text="History",font=ctk.CTkFont(size=22,weight="bold")
                     ).grid(row=0,column=0,sticky="w")
        ctk.CTkButton(hdr,text="Clear All",width=90,height=32,
                      fg_color="#EF5350",hover_color="#C62828",
                      font=ctk.CTkFont(size=11),
                      command=self._clr_hist).grid(row=0,column=1)
        ctk.CTkLabel(pg,text="Last 500 completed downloads.",
                     font=ctk.CTkFont(size=11),text_color="#888"
                     ).grid(row=1,column=0,sticky="w",padx=24,pady=(0,6))
        self._hscr=ctk.CTkScrollableFrame(pg,fg_color="transparent")
        self._hscr.grid(row=2,column=0,sticky="nsew",padx=16,pady=(0,16))
        self._hscr.columnconfigure(0,weight=1)
        return pg

    def _lhist(self):
        for w in self._hscr.winfo_children(): w.destroy()
        hist=load_hist()
        if not hist:
            ctk.CTkLabel(self._hscr,text="No history yet.",
                         font=ctk.CTkFont(size=13),text_color="#555"
                         ).grid(row=0,column=0,pady=60); return
        dark=ctk.get_appearance_mode()=="Dark"
        for i,e in enumerate(reversed(hist)):
            c=ctk.CTkFrame(self._hscr,corner_radius=8,
                           fg_color=("#2b2b2b" if dark else "#f4f4f4"))
            c.grid(row=i,column=0,sticky="ew",padx=4,pady=3)
            c.columnconfigure(0,weight=1)
            ctk.CTkLabel(c,text=(e.get("title") or e.get("url",""))[:80],anchor="w",
                         font=ctk.CTkFont(size=12,weight="bold")
                         ).grid(row=0,column=0,sticky="w",padx=12,pady=(8,2))
            ctk.CTkLabel(c,
                         text=f"{e.get('date','')[:19].replace('T',' ')}   {e.get('url','')[:60]}",
                         anchor="w",font=ctk.CTkFont(size=10),text_color="#888"
                         ).grid(row=1,column=0,sticky="w",padx=12,pady=(0,8))

    def _clr_hist(self):
        if messagebox.askyesno("Clear","Delete all history?"):
            save_hist([]); self._lhist()

    # ── settings ──────────────────────────────────────────────────────────────

    def _pg_cfg(self):
        pg=ctk.CTkScrollableFrame(self._c,fg_color="transparent")
        pg.columnconfigure(1,weight=1)
        ctk.CTkLabel(pg,text="Settings",font=ctk.CTkFont(size=22,weight="bold")
                     ).grid(row=0,column=0,columnspan=2,sticky="w",padx=24,pady=(22,16))
        ff=bool(FFMPEG); fp=bool(FFPROBE)
        ctk.CTkLabel(pg,
                     text=f"FFmpeg:  {'✓ Found' if ff else '✗ Not found'}     "
                          f"FFprobe:  {'✓ Found — thumbnail embed active' if fp else '✗ Not found — thumbnail embed disabled'}",
                     font=ctk.CTkFont(size=11),
                     text_color="#66BB6A" if fp else "#FFA726"
                     ).grid(row=1,column=0,columnspan=2,sticky="w",padx=24,pady=(0,14))
        self._cv={}
        rows=[("Default Download Path","path"),("Concurrent Downloads","conc"),
              ("Default Subtitle Language","sub_lang"),
              ("Embed Thumbnail","thumb"),("Embed Metadata","meta"),
              ("FFmpeg Path","ffmpeg")]
        for r,(lbl,key) in enumerate(rows,start=2):
            ctk.CTkLabel(pg,text=lbl,font=ctk.CTkFont(size=12),anchor="w"
                         ).grid(row=r,column=0,sticky="w",padx=24,pady=7)
            if key=="path":
                self._cv["path"]=ctk.StringVar(value=self.cfg.get("download_path",""))
                f=ctk.CTkFrame(pg,fg_color="transparent")
                f.grid(row=r,column=1,sticky="ew",padx=(0,24))
                f.columnconfigure(0,weight=1)
                ctk.CTkEntry(f,textvariable=self._cv["path"]).grid(row=0,column=0,sticky="ew",padx=(0,8))
                ctk.CTkButton(f,text="Browse",width=70,
                              command=lambda:self._cv["path"].set(filedialog.askdirectory() or self._cv["path"].get())
                              ).grid(row=0,column=1)
            elif key=="conc":
                self._cv["conc"]=ctk.IntVar(value=self.cfg.get("concurrent",3))
                f=ctk.CTkFrame(pg,fg_color="transparent")
                f.grid(row=r,column=1,sticky="w",padx=(0,24),pady=7)
                lbl2=ctk.CTkLabel(f,text=str(self._cv["conc"].get()),width=24)
                sl=ctk.CTkSlider(f,from_=1,to=8,number_of_steps=7,
                                  variable=self._cv["conc"],width=180,
                                  command=lambda v,l=lbl2:l.configure(text=str(int(float(v)))))
                sl.pack(side="left"); lbl2.pack(side="left",padx=(8,0))
            elif key=="sub_lang":
                self._cv["sub_lang"]=ctk.StringVar(value=self.cfg.get("subtitle_lang","en"))
                ctk.CTkOptionMenu(pg,variable=self._cv["sub_lang"],values=SUBTITLE_LANGS,width=110
                                  ).grid(row=r,column=1,sticky="w",padx=(0,24),pady=7)
            elif key in ("thumb","meta"):
                sk="embed_thumbnail" if key=="thumb" else "embed_metadata"
                self._cv[key]=ctk.BooleanVar(value=self.cfg.get(sk,True))
                ctk.CTkSwitch(pg,text="",variable=self._cv[key]
                              ).grid(row=r,column=1,sticky="w",padx=(0,24),pady=7)
            elif key=="ffmpeg":
                self._cv["ffmpeg"]=ctk.StringVar(value=self.cfg.get("ffmpeg_path",FFMPEG))
                f=ctk.CTkFrame(pg,fg_color="transparent")
                f.grid(row=r,column=1,sticky="ew",padx=(0,24))
                f.columnconfigure(0,weight=1)
                ctk.CTkEntry(f,textvariable=self._cv["ffmpeg"]).grid(row=0,column=0,sticky="ew",padx=(0,8))
                ctk.CTkButton(f,text="Browse",width=70,
                              command=lambda:self._cv["ffmpeg"].set(
                                  filedialog.askopenfilename() or self._cv["ffmpeg"].get())
                              ).grid(row=0,column=1)
        ctk.CTkButton(pg,text="Save Settings",height=40,
                      font=ctk.CTkFont(size=13,weight="bold"),
                      command=self._save_cfg
                      ).grid(row=len(rows)+2,column=0,columnspan=2,
                             sticky="w",padx=24,pady=20)
        return pg

    def _save_cfg(self):
        self.cfg.update({
            "download_path":  self._cv["path"].get(),
            "concurrent":     int(float(self._cv["conc"].get())),
            "subtitle_lang":  self._cv["sub_lang"].get(),
            "embed_thumbnail":self._cv["thumb"].get(),
            "embed_metadata": self._cv["meta"].get(),
            "ffmpeg_path":    self._cv["ffmpeg"].get(),
        })
        save_cfg(self.cfg)
        messagebox.showinfo("Settings","Saved!")

    # ── update pump ───────────────────────────────────────────────────────────

    def _enq(self, it): self._uq.put(it)

    def _poll(self):
        try:
            while True:
                it=self._uq.get_nowait(); self._apply(it)
        except queue.Empty:
            pass
        self.after(150,self._poll)

    def _apply(self, it: DLItem):
        if it.iid in self._cards:
            self._cards[it.iid].refresh()
        else:
            self._emp.grid_remove()
            dark=ctk.get_appearance_mode()=="Dark"
            card=Card(self._scr,it,
                      on_cancel=self.mgr.cancel,
                      on_retry=self._retry,
                      fg_color=("#2b2b2b" if dark else "#f0f0f0"))
            card.grid(row=len(self._cards),column=0,sticky="ew",padx=4,pady=4)
            self._cards[it.iid]=card

    def _retry(self,it:DLItem):
        self.mgr.add(it.url,out=it.cfg.get("download_path"),fmt_h=it.fmt_h)

    def _br(self,var):
        d=filedialog.askdirectory(initialdir=var.get())
        if d: var.set(d)

    def _theme(self):
        new="Light" if ctk.get_appearance_mode()=="Dark" else "Dark"
        ctk.set_appearance_mode(new)
        self.cfg["theme"]=new.lower(); save_cfg(self.cfg)


# ══════════════════════════════════════════════════════════════════════════════

if __name__=="__main__":
    app=App()
    app.lift()
    app.attributes("-topmost",True)
    app.after(300,lambda:app.attributes("-topmost",False))
    app.focus_force()
    app.mainloop()
