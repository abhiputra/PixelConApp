"""
ui/worker.py
------------
QThread-based processing worker.

Image processing (especially Floyd-Steinberg + heavy FX) can take 1–5 seconds
on typical images. Running this on the main thread freezes the UI — which would
be the singlemost unforgivable sin in desktop app development. This worker
runs the pipeline in a separate thread and emits signals back to the UI.

Cancellation
------------
cancel() sets a thread-safe flag (threading.Event, safe to set from the
main thread while the worker thread reads it). The pipeline checks this
flag at every stage boundary — and between individual FX passes — via the
`should_cancel` callback, raising PipelineCancelled to bail out early
instead of running the rest of the 8-stage chain to completion.

This matters because of a real bug that used to exist here: cancel() was
purely cosmetic (it only suppressed the final `finished` signal — the
pipeline kept running regardless), and MainWindow would `wait()` for a
short fixed timeout, NOT check whether that wait actually succeeded, and
then drop its reference to the still-running QThread to start a new one.
Once nothing in Python referenced that old QThread object anymore, it got
garbage-collected while the underlying C++ thread was still alive —
which is exactly what "QThread: Destroyed while thread is still running"
means. Now that cancellation is responsive (bounded to roughly one stage's
duration), MainWindow can safely wait for the thread to actually stop
before ever discarding it. See ui/main_window.py for the other half of
this fix.
"""

import threading
from PySide6.QtCore import QThread, Signal
from PIL import Image
from core.pipeline import run_pipeline, PipelineConfig, PipelineCancelled


class ProcessingWorker(QThread):
    """
    Runs the full PixelForge processing pipeline on a background thread.

    Signals:
        finished(image, palette):     Emitted on successful completion
        cancelled():                  Emitted when cancel() interrupted the run
        error(message):               Emitted if processing raised a real error
        progress(step, total, label): Emitted at each pipeline stage
    """

    finished  = Signal(object, list)   # (PIL Image, palette_colors)
    cancelled = Signal()
    error     = Signal(str)
    progress  = Signal(int, int, str)  # (current_step, total_steps, label)

    def __init__(self, image: Image.Image, config: PipelineConfig, parent=None):
        """Neither argument may change while this runs. Pass a copy of a live config."""
        super().__init__(parent)
        self._image = image
        self._config = config
        # threading.Event instead of a plain bool: this flag is written from
        # the main thread (cancel()) and read from the worker thread (run()).
        # CPython's GIL makes a bare bool "safe enough" in practice, but
        # Event is the correct, explicit primitive for cross-thread signaling
        # and costs nothing here.
        self._cancel_event = threading.Event()

    def cancel(self):
        """
        Request cancellation. The pipeline checks this at the next stage
        boundary (or next FX pass) and stops there — typically within tens
        of milliseconds, not after the full remaining pipeline.
        """
        self._cancel_event.set()

    def is_cancel_requested(self) -> bool:
        return self._cancel_event.is_set()

    def run(self):
        try:
            result_img, palette = run_pipeline(
                self._image,
                self._config,
                on_progress=self._emit_progress,
                should_cancel=self._cancel_event.is_set,
            )
            # Re-check after the pipeline returns: it's possible the very
            # last stage finished right as cancel() was called, just past
            # the last checkpoint. Treat that as cancelled too rather than
            # pushing a stale result into the UI.
            if self._cancel_event.is_set():
                self.cancelled.emit()
            else:
                self.finished.emit(result_img, palette)

        except PipelineCancelled:
            self.cancelled.emit()

        except Exception as e:
            import traceback
            self.error.emit(f"{type(e).__name__}: {e}\n\n{traceback.format_exc()}")

    def _emit_progress(self, step: int, total: int, label: str):
        # Still emit progress right up until cancellation — harmless, and
        # keeps the progress bar honest about what was actually attempted.
        self.progress.emit(step, total, label)
