#!/usr/bin/env python3
"""
WSL2 繁體中文語音輸入 Daemon
- Qwen3-ASR + OpenCC
- GPU 自動偵測（CUDA bfloat16 → CPU float32 fallback）
- Unix socket + TCP 雙重監聽
"""

import os
import selectors
import socket
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np
import sounddevice as sd
import torch
from opencc import OpenCC
from qwen_asr import Qwen3ASRModel

# --- Config ---
SOCK_PATH = "/tmp/stt.sock"
PID_FILE = "/tmp/stt_daemon.pid"
STATE_FILE = "/tmp/stt_state"
TCP_HOST = "127.0.0.1"
TCP_PORT = 19876
MODEL_NAME = "Qwen/Qwen3-ASR-1.7B"
SAMPLE_RATE = 16000
LANGUAGE = "Chinese"
CONTEXT = (
    "請忠實逐字轉錄。語音主要是臺灣繁體中文，可能混用英文技術術語。"
    "常用專有名詞：OMP、Codex、WezTerm、LLM、prompt、judge model、"
    "OpenCode、Claude Code、GitHub、Python、CUDA、L2、L3。"
)
CLIP_THRESHOLD = 0.999

cc = OpenCC("s2twp")


def detect_device() -> tuple[str, torch.dtype]:
    """Select the best available device for the local ASR model."""
    if torch.cuda.is_available():
        return "cuda:0", torch.bfloat16
    return "cpu", torch.float32


class STTDaemon:
    def __init__(self):
        self.model = None
        self.recording = False
        self.transcribing = False
        self.frames = []
        self.stream = None
        self.lock = threading.Lock()

    def load_model(self):
        device, dtype = detect_device()
        dtype_name = str(dtype).removeprefix("torch.")
        print(
            f"[daemon] 載入模型 {MODEL_NAME} ({device}/{dtype_name})...",
            file=sys.stderr,
            flush=True,
        )
        self.model = Qwen3ASRModel.from_pretrained(
            MODEL_NAME,
            dtype=dtype,
            device_map=device,
            max_inference_batch_size=1,
        )
        print("[daemon] 模型就緒，等待觸發", file=sys.stderr, flush=True)

    def audio_callback(self, indata, _frames, _time, status):
        if status:
            print(f"[audio] 輸入警告: {status}", file=sys.stderr, flush=True)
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
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="float32",
            callback=self.audio_callback,
        )
        self.stream.start()
        Path(STATE_FILE).write_text("recording")
        print("[daemon] ● 錄音中", file=sys.stderr, flush=True)
        return "recording"

    def _collect_recording(self) -> np.ndarray | None:
        with self.lock:
            if not self.recording:
                return None
            self.recording = False
            self.transcribing = True

        self.stream.stop()
        self.stream.close()
        self.stream = None

        audio = np.concatenate(self.frames).flatten().astype(np.float32)
        self.frames = []
        return audio

    def _reject_short_audio(self, audio: np.ndarray) -> bool:
        if len(audio) >= SAMPLE_RATE * 0.3:
            return False
        with self.lock:
            self.transcribing = False
        Path(STATE_FILE).write_text("idle")
        print("[daemon] 太短，跳過", file=sys.stderr, flush=True)
        return True

    @staticmethod
    def _log_audio_quality(audio: np.ndarray):
        absolute = np.abs(audio)
        peak = float(np.max(absolute)) if absolute.size else 0.0
        clipped = int(np.count_nonzero(absolute >= CLIP_THRESHOLD))
        clipped_ratio = clipped / absolute.size if absolute.size else 0.0
        duration = absolute.size / SAMPLE_RATE
        print(
            f"[audio] {duration:.2f}s, peak={peak:.3f}, "
            f"clipped={clipped_ratio:.3%}",
            file=sys.stderr,
            flush=True,
        )
        if clipped:
            print(
                "[audio] ⚠ 偵測到削波，請降低麥克風增益",
                file=sys.stderr,
                flush=True,
            )

    def _recognize(self, audio: np.ndarray) -> str:
        self._log_audio_quality(audio)
        print("[daemon] 辨識中...", file=sys.stderr, end=" ", flush=True)
        results = self.model.transcribe(
            audio=(audio, SAMPLE_RATE),
            context=CONTEXT,
            language=LANGUAGE,
        )
        text = cc.convert(results[0].text.strip())
        if not text:
            print("未偵測到語音", file=sys.stderr, flush=True)
            return "no_speech"
        clip(text)
        print(f"✓ {text}", file=sys.stderr, flush=True)
        return text

    def stop_and_transcribe_async(self) -> str:
        """Stop recording and transcribe in a background thread."""
        audio = self._collect_recording()
        if audio is None:
            return "not_recording"
        if self._reject_short_audio(audio):
            return "too_short"

        Path(STATE_FILE).write_text("transcribing")
        threading.Thread(
            target=self._transcribe,
            args=(audio,),
            daemon=True,
        ).start()
        return "transcribing"

    def stop_and_transcribe_sync(self) -> str:
        """Stop recording and return the transcription."""
        audio = self._collect_recording()
        if audio is None:
            return "not_recording"
        if self._reject_short_audio(audio):
            return "too_short"

        Path(STATE_FILE).write_text("transcribing")
        try:
            return self._recognize(audio)
        finally:
            with self.lock:
                self.transcribing = False
            Path(STATE_FILE).write_text("idle")

    def _transcribe(self, audio: np.ndarray):
        try:
            self._recognize(audio)
        finally:
            with self.lock:
                self.transcribing = False
            Path(STATE_FILE).write_text("idle")

    def toggle(self) -> str:
        if not self.recording:
            return self.start_recording()
        return self.stop_and_transcribe_async()

    def toggle_wait(self) -> str:
        if not self.recording:
            return self.start_recording()
        return self.stop_and_transcribe_sync()

    def get_status(self) -> str:
        if self.transcribing:
            return "transcribing"
        if self.recording:
            return "recording"
        return "idle"


# --- Clipboard ---

def clip(text: str):
    """Copy text to the Windows clipboard, falling back to X11."""
    try:
        p = subprocess.Popen(["/mnt/c/WINDOWS/System32/clip.exe"],
                             stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
        p.communicate(text.encode("utf-8"), timeout=3)
        if p.returncode != 0:
            raise RuntimeError("clip.exe failed")
    except Exception:
        try:
            p = subprocess.Popen(["xclip", "-selection", "clipboard"],
                                 stdin=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL)
            p.communicate(text.encode("utf-8"), timeout=3)
            if p.returncode != 0:
                raise RuntimeError("xclip failed")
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
