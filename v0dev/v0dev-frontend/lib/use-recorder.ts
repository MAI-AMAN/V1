import { useCallback, useEffect, useRef, useState } from "react";

/** The builder reads the first 3 minutes, so recording longer would only waste memory. */
const MAX_SECONDS = 180;

/** Records a browser tab or window and returns it as a video file. */
export function useRecorder(onDone: (file: File) => void, onMessage: (message: string) => void) {
  const recorder = useRef<MediaRecorder | null>(null);
  const starting = useRef(false);
  const gone = useRef(false);
  const [seconds, setSeconds] = useState<number | null>(null);
  const recording = seconds !== null;

  const stop = useCallback(() => {
    if (recorder.current && recorder.current.state !== "inactive") recorder.current.stop();
  }, []);

  useEffect(() => {
    if (!recording) return;
    const started = Date.now();
    const timer = window.setInterval(() => {
      const passed = Math.floor((Date.now() - started) / 1000);
      setSeconds(Math.min(passed, MAX_SECONDS));
      if (passed >= MAX_SECONDS && recorder.current?.state === "recording") {
        onMessage("Recording stopped at 3 minutes, the longest v0dev can use.");
        stop();
      }
    }, 500);
    return () => window.clearInterval(timer);
  }, [recording, onMessage, stop]);

  useEffect(() => {
    gone.current = false;
    return () => {
      gone.current = true;
      recorder.current?.stream.getTracks().forEach((track) => track.stop());
    };
  }, []);

  const start = useCallback(async () => {
    if (!navigator.mediaDevices?.getDisplayMedia || !("MediaRecorder" in window)) {
      onMessage("This browser can't record the screen. Upload a video instead.");
      return;
    }
    if (starting.current) return;
    starting.current = true;
    let stream: MediaStream | null = null;
    const release = () => stream?.getTracks().forEach((track) => track.stop());
    try {
      stream = await navigator.mediaDevices.getDisplayMedia({
        video: { displaySurface: "browser", frameRate: 30 },
        audio: false,
      });
      // The page may have been left while the browser was asking what to share.
      if (gone.current) return release();
      const chunks: Blob[] = [];
      const next = new MediaRecorder(stream, { videoBitsPerSecond: 8_000_000 });
      next.ondataavailable = (event) => event.data.size > 0 && chunks.push(event.data);
      next.onstop = () => {
        release();
        if (gone.current) return;
        setSeconds(null);
        if (chunks.length) onDone(new File(chunks, "recording.webm", { type: "video/webm" }));
        else onMessage("Nothing was recorded. Try again.");
      };
      // The browser's own "Stop sharing" button ends the recording too.
      stream.getVideoTracks()[0].onended = () => next.state !== "inactive" && next.stop();
      next.start(1000);
      recorder.current = next;
      setSeconds(0);
    } catch (problem) {
      release();
      const { name, message } = problem as Error;
      // Closing the browser's own picker is a choice, not a problem. A block by the computer is one.
      if (name !== "NotAllowedError") onMessage("The recording couldn't start. Try again.");
      else if (/system/i.test(message)) onMessage("Your computer blocks screen recording for this browser. Allow it in system settings.");
    } finally {
      starting.current = false;
    }
  }, [onDone, onMessage]);

  return { seconds, recording, start, stop };
}
