"""Bounded, connection-local animation playback and reliable recovery."""
import logging
import os
import select
import struct
import subprocess
import threading
import time
import types
from collections import deque
from pycozmo.audio import u_law_encoding

LOG = logging.getLogger(__name__)

def install_recovery(cli):
    sender = cli.conn.send_thread
    sender.roverd_retries = 0
    head = None
    last = time.perf_counter()
    def retry(self):
        nonlocal head, last
        now = time.perf_counter()
        with self.lock:
            pending = self.window.get()
        current = pending[0][0] if pending else None
        if current != head or current is None:
            head, last = current, now
        if pending and now-last >= .1:
            last = now
            self.roverd_retries += 1
            return pending
        return []
    original = sender._send_packets
    def separate(self, packets, last_ack):
        for seq, packet in packets:
            original([(seq, packet)], last_ack)
    sender._resend_messages = types.MethodType(retry, sender)
    sender._send_packets = types.MethodType(separate, sender)

def ulaw(sample):
    # Cozmo expects PyCozmo's wire representation, not standard G.711.
    # Verified by the controlled hardware encoder A/B test.
    return u_law_encoding(sample) & 255

class Animation:
    def __init__(self, robot, cli):
        self.robot, self.cli = robot, cli
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.face = None
        self.frames = 0
        self.backoffs = 0
        self.play_thread = threading.Thread(target=self.play_loop,daemon=True,name="cozmo-animation")
        self.stream_audio = deque(maxlen=12)
        self.stream_thread = None

    def start(self):
        self.play_thread.start()
        if getattr(self.robot, "speaker_stream_url", ""):
            self.stream_thread = threading.Thread(target=self.stream_loop, daemon=True, name="cozmo-speaker-rtsp")
            self.stream_thread.start()

    def stream_loop(self):
        # Keep the server's Opus track open across utterances. Decode to
        # Cozmo's native 30 Hz mono PCM frames, without local synthesis.
        while not self.stop.is_set():
            proc = None
            try:
                proc = subprocess.Popen([
                    "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-rtsp_transport", "udp", "-timeout", "5000000",
                    "-i", self.robot.speaker_stream_url, "-map", "0:a:0",
                    "-vn", "-ac", "1", "-ar", "22320", "-f", "s16le", "pipe:1"],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                pending = bytearray()
                last_data = time.monotonic()
                while not self.stop.is_set():
                    if not select.select([proc.stdout], [], [], .1)[0]:
                        if time.monotonic() - last_data > 10:
                            raise RuntimeError("Speaker stream timed out")
                        continue
                    chunk = os.read(proc.stdout.fileno(), 8192)
                    if not chunk:
                        raise RuntimeError("Speaker stream ended")
                    last_data = time.monotonic()
                    pending.extend(chunk)
                    while len(pending) >= 1488:
                        pcm = bytes(pending[:1488])
                        del pending[:1488]
                        with self.lock:
                            self.stream_audio.append(pcm)
                            self.robot.last_tts_frames += 1
                            self.robot.last_tts_error = None
            except Exception as exc:
                if not self.stop.is_set():
                    self.robot.last_tts_error = str(exc)[:180]
                    LOG.debug("Speaker RTSP reconnect: %s", exc)
            finally:
                if proc is not None:
                    if proc.poll() is None:
                        proc.kill()
                    proc.wait()
                    proc.stdout.close()
                with self.lock:
                    self.stream_audio.clear()
            self.stop.wait(1)

    def stream_frame(self):
        if not self.stream_audio:
            return None
        pcm = self.stream_audio.popleft()
        samples = struct.unpack("<744h", pcm)
        # Fixed linear scaling retains the local speaker calibration without
        # normalizing every frame (which would amplify idle noise).
        gain = self.robot.playback_gain / 32768
        if not gain or not self.robot.speaker_volume or not any(samples):
            return None
        return bytes(ulaw(max(-32768, min(32767, round(s * gain)))) for s in samples)

    def play_loop(self):
        from pycozmo.protocol_encoder import OutputAudio, OutputSilence, DisplayImage
        sender = self.cli.conn.send_thread
        try:
            applied_volume = None
            while not self.stop.is_set():
                start = time.monotonic()
                with self.robot.lock:
                    if self.robot.client is not self.cli or not self.robot.ready:
                        return
                    with sender.lock:
                        pending = len(sender.window.get())
                    if pending >= 4 or sender.queue.qsize() or start-self.robot._animation_control_at < .08:
                        self.backoffs += 1
                        with self.lock:
                            if self.stream_audio:
                                self.stream_audio.popleft()
                    else:
                        if applied_volume != self.robot.speaker_volume:
                            self.cli.set_volume(self.robot.speaker_volume)
                            applied_volume = self.robot.speaker_volume
                        with self.lock:
                            sample = self.stream_frame()
                            face,self.face = self.face,None
                        if sample is not None:
                            self.cli.conn.send(OutputAudio(samples=sample))
                            self.robot.last_tts_played_at = time.monotonic()
                        elif face is not None:
                            self.cli.conn.send(OutputSilence())
                        if sample is not None or face is not None:
                            self.frames += 1
                        if face is not None:
                            self.cli.conn.send(DisplayImage(image=face))
                            if sample is None:
                                self.cli.conn.send(OutputSilence())
                            self.robot.face_frames_sent += 1
                self.stop.wait(max(0,1/30-(time.monotonic()-start)))
        except Exception as exc:
            if not self.stop.is_set():
                self.robot.last_tts_error = str(exc)[:180]
                LOG.exception("Animation sender stopped")

    def close(self):
        self.stop.set()
        self.play_thread.join(timeout=1)
        if self.stream_thread is not None:
            self.stream_thread.join(timeout=2)

