#!/usr/bin/env python3
"""
WSL2 繁體中文語音輸入 Daemon
- faster-whisper + OpenCC
- GPU 自動偵測（CUDA → CPU fallback）
- Unix socket + TCP 雙重監聽
"""

import os
import sys
import socket
import selectors
import threading
import subprocess
import numpy as np
import sounddevice as sd
from pathlib import Path
from faster_whisper import WhisperModel
from opencc import OpenCC

# --- Config ---
SOCK_PATH = "/tmp/stt.sock"
PID_FILE = "/tmp/stt_daemon.pid"
STATE_FILE = "/tmp/stt_state"
TCP_HOST = "127.0.0.1"
TCP_PORT = 19876
MODEL_SIZE = "large-v3-turbo"
SAMPLE_RATE = 16000
PROMPT = "以下是普通話的句子，請以繁體中文輸出。"

cc = OpenCC("s2twp")


def detect_device():
    """Auto-detect GPU availability. Returns (device, compute_type)."""
    try:
        import ctranslate2
        if "cuda" in ctranslate2.get_supported_compute_types("cuda"):
            return "cuda", "float16"
    except Exception:
        pass
    # CPU fallback
    return "cpu", "int8"


class STTDaemon:
    def __init__(self):
        self.model = None
        self.recording = False
        self.transcribing = False
        self.frames = []
        self.stream = None
        self.lock = threading.Lock()

    def load_model(self):
        device, compute = detect_device()
        print(f"[daemon] 載入模型 {MODEL_SIZE} ({device}/{compute})...",
              file=sys.stderr, flush=True)
        self.model = WhisperModel(MODEL_SIZE, device=device, compute_type=compute)
        print("[daemon] 模型就緒，等待觸發", file=sys.stderr, flush=True)

    def audio_callback(self, indata, *_):
        self.frames.append(indata.copy())

    def start_recording(self) -> str:
        with self.lock:
            if self.recording:
                return "already_recording"
            if self.transcribing:
                return "transcribing"
            self.recording = True
            self.frames = []

        self.stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32",
            callback=self.audio_callback
        )
        self.stream.start()
        Path(STATE_FILE).write_text("recording")
        print("[daemon] ● 錄音中", file=sys.stderr, flush=True)
        return "recording"

    def stop_and_transcribe_async(self) -> str:
        """Stop recording and transcribe in background thread. Returns immediately."""
        with self.lock:
            if not self.recording:
                return "not_recording"
            self.recording = False
            self.transcribing = True

        self.stream.stop()
        self.stream.close()
        self.stream = None

        audio = np.concatenate(self.frames).flatten().astype(np.float32)
        self.frames = []

        if len(audio) < SAMPLE_RATE * 0.3:
            with self.lock:
                self.transcribing = False
            Path(STATE_FILE).write_text("idle")
            print("[daemon] 太短，跳過", file=sys.stderr, flush=True)
            return "too_short"

        Path(STATE_FILE).write_text("transcribing")
        threading.Thread(target=self._transcribe, args=(audio,), daemon=True).start()
        return "transcribing"

    def stop_and_transcribe_sync(self) -> str:
        """Stop recording and transcribe synchronously. Returns text."""
        with self.lock:
            if not self.recording:
                return "not_recording"
            self.recording = False
            self.transcribing = True

        self.stream.stop()
        self.stream.close()
        self.stream = None

        audio = np.concatenate(self.frames).flatten().astype(np.float32)
        self.frames = []

        if len(audio) < SAMPLE_RATE * 0.3:
            with self.lock:
                self.transcribing = False
            Path(STATE_FILE).write_text("idle")
            print("[daemon] 太短，跳過", file=sys.stderr, flush=True)
            return "too_short"

        Path(STATE_FILE).write_text("transcribing")
        try:
            print("[daemon] 辨識中...", file=sys.stderr, end=" ", flush=True)
            segs, _ = self.model.transcribe(
                audio, language="zh", initial_prompt=PROMPT,
                beam_size=5, vad_filter=True
            )
            text = cc.convert("".join(s.text for s in segs).strip())
            if text:
                clip(text)
                print(f"✓ {text}", file=sys.stderr, flush=True)
                return text
            else:
                print("未偵測到語音", file=sys.stderr, flush=True)
                return "no_speech"
        finally:
            with self.lock:
                self.transcribing = False
            Path(STATE_FILE).write_text("idle")

    def _transcribe(self, audio: np.ndarray):
        try:
            print("[daemon] 辨識中...", file=sys.stderr, end=" ", flush=True)
            segs, _ = self.model.transcribe(
                audio, language="zh", initial_prompt=PROMPT,
                beam_size=5, vad_filter=True
            )
            text = cc.convert("".join(s.text for s in segs).strip())
            if text:
                clip(text)
                print(f"✓ {text}", file=sys.stderr, flush=True)
            else:
                print("未偵測到語音", file=sys.stderr, flush=True)
        finally:
            with self.lock:
                self.transcribing = False
            Path(STATE_FILE).write_text("idle")

    def toggle(self) -> str:
        if not self.recording:
            return self.start_recording()
        else:
            return self.stop_and_transcribe_async()

    def toggle_wait(self) -> str:
        if not self.recording:
            return self.start_recording()
        else:
            return self.stop_and_transcribe_sync()

    def get_status(self) -> str:
        if self.transcribing:
            return "transcribing"
        if self.recording:
            return "recording"
        return "idle"


# --- Clipboard ---

def clip(text: str):
    """Copy text to clipboard. Tries xclip, falls back to clip.exe."""
    try:
        p = subprocess.Popen(["xclip", "-selection", "clipboard"],
                             stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        _, err = p.communicate(text.encode("utf-8"), timeout=3)
        if p.returncode != 0:
            raise RuntimeError(err)
    except Exception:
        try:
            p = subprocess.Popen(["clip.exe"], stdin=subprocess.PIPE)
            p.communicate(text.encode("utf-8"), timeout=3)
        except Exception:
            print("[daemon] 剪貼簿寫入失敗", file=sys.stderr, flush=True)


# --- Server ---

def cleanup():
    for f in [SOCK_PATH, PID_FILE, STATE_FILE]:
        try:
            os.unlink(f)
        except OSError:
            pass


def handle_conn(conn, daemon, stop_event):
    try:
        cmd = conn.recv(64).decode().strip()
        if cmd == "toggle":
            result = daemon.toggle()
        elif cmd == "toggle_wait":
            result = daemon.toggle_wait()
        elif cmd == "status":
            result = daemon.get_status()
        elif cmd == "stop":
            try:
                conn.sendall(b"bye")
            except BrokenPipeError:
                pass
            stop_event.set()
            return
        else:
            result = "unknown"
        try:
            conn.sendall(result.encode())
        except BrokenPipeError:
            print(f"[daemon] client 已斷線，結果: {result[:50]}",
                  file=sys.stderr, flush=True)
    finally:
        conn.close()


def run_server(daemon):
    cleanup()
    Path(PID_FILE).write_text(str(os.getpid()))
    stop_event = threading.Event()

    # Unix socket (for CLI 'v' command)
    unix_srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    unix_srv.bind(SOCK_PATH)
    unix_srv.listen(5)
    os.chmod(SOCK_PATH, 0o600)

    # TCP socket (for WezTerm direct connect)
    tcp_srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    tcp_srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    tcp_srv.bind((TCP_HOST, TCP_PORT))
    tcp_srv.listen(5)

    print(f"[daemon] 監聽 {SOCK_PATH} + {TCP_HOST}:{TCP_PORT}",
          file=sys.stderr, flush=True)

    sel = selectors.DefaultSelector()
    sel.register(unix_srv, selectors.EVENT_READ)
    sel.register(tcp_srv, selectors.EVENT_READ)

    try:
        while not stop_event.is_set():
            events = sel.select(timeout=1)
            for key, _ in events:
                conn, _ = key.fileobj.accept()
                handle_conn(conn, daemon, stop_event)
    finally:
        sel.close()
        unix_srv.close()
        tcp_srv.close()
        cleanup()


def send_cmd(cmd: str) -> str:
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(SOCK_PATH)
    sock.sendall(cmd.encode())
    result = sock.recv(4096).decode()
    sock.close()
    return result


def main():
    if Path(PID_FILE).exists():
        pid = int(Path(PID_FILE).read_text().strip())
        try:
            os.kill(pid, 0)
            print(f"[daemon] 已在執行中 (PID {pid})，先關閉舊的...",
                  file=sys.stderr, flush=True)
            send_cmd("stop")
            import time
            time.sleep(1)
        except (ProcessLookupError, ConnectionRefusedError, FileNotFoundError):
            cleanup()

    daemon = STTDaemon()
    daemon.load_model()
    run_server(daemon)


if __name__ == "__main__":
    main()
