"""Live transport state (M6 S3): one `LiveHandle` per session, holding the S2 `LiveSession`, its executors,
the script runner and the open `/ws/live/{id}` connections.

* No `LiveSession` call runs on the event loop (Security, #85 S3 condition 1): the runner's calls go to a
  one-thread input executor, every other call (REST controls, snapshots, acks, heartbeats) to a small control
  executor. The session lock serialises them; retrieval runs outside it.
* Subscribers only enqueue (condition 2): the session calls `Connection.on_frame` under its lock, which
  hands the frame to the loop (`call_soon_threadsafe`) into a bounded queue; a full queue closes the socket
  1013.
* The role filter is here, at fan-out (#61): a connection receives only its own stream, and an `exec`
  connection additionally only the Executive event types.
* `viewers.updated` is merged per `LIVE_VIEWERS_COALESCE_MS` (§7, Security B1).
* At start the live adapters are warmed (`app.live.warmup`) before the input begins, for at most
  `WARM_UP_WAIT_S`; the warm-up finishes in the background if it takes longer.

Logs carry stage and error type names only: never transcript or question text, session IDs or object IDs.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import logging
import math
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from app.live.clock import iso_ms
from app.live.runner import run_script
from app.live.session import LiveSession
from app.ws_guard import _Bucket as TokenBucket

log = logging.getLogger("app.live")

EXEC_TYPES = frozenset({"session.state", "exec.display", "reminder.triggered", "heartbeat"})
QUEUE_MAX = 256  # frames waiting for one socket; a client this far behind is closed 1013 and reconnects
CONTROL_WORKERS = 2
MAX_DURATION_POLL_S = 1.0
WARM_UP_WAIT_S = 1.0  # the most a session start waits for the warm-up


@dataclass
class Viewer:
    connection_id: str
    name: str
    role: str
    stream: str
    connected_at: str
    oid: str
    announced: bool = False

    def public(self) -> dict[str, Any]:
        """The `viewers.updated` entry: names only, never object IDs."""
        return {
            "connection_id": self.connection_id,
            "name": self.name,
            "role": self.role,
            "stream": self.stream,
            "connected_at": self.connected_at,
        }


@dataclass
class Connection:
    """One accepted socket's outbound side: a bounded queue filled from the session's fan-out."""

    stream: str
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(QUEUE_MAX))
    overflow: asyncio.Event = field(default_factory=asyncio.Event)
    closed: bool = False

    def on_frame(self, stream: str, frame: dict[str, Any]) -> None:
        """Session subscriber (runs in an executor thread under the session lock): filter, then enqueue."""
        if self.closed or stream != self.stream:
            return
        if self.stream == "exec" and frame["type"] not in EXEC_TYPES:
            return
        self.loop.call_soon_threadsafe(self.put, frame)

    def put(self, frame: dict[str, Any]) -> None:
        if self.overflow.is_set():
            return
        try:
            self.queue.put_nowait(frame)
        except asyncio.QueueFull:
            log.warning("live socket queue full: stream=%s", self.stream)
            self.overflow.set()


class LiveHandle:
    def __init__(
        self,
        session: LiveSession,
        *,
        settings: Any,
        clock: Any,
        script: dict[str, Any] | None,
        warm_up: Callable[[], Any] | None = None,
    ) -> None:
        self.session = session
        self._warm_up = warm_up
        self.settings = settings
        self.clock = clock
        self.script = script
        self._input = ThreadPoolExecutor(1, thread_name_prefix="live-input")
        self._control = ThreadPoolExecutor(CONTROL_WORKERS, thread_name_prefix="live-control")
        self._shut = False
        self.viewers: dict[str, Viewer] = {}
        self._connections = 0
        self._tasks: set[asyncio.Task] = set()
        self.runner: asyncio.Task | None = None
        self._timer: asyncio.Task | None = None
        self._last_viewers: list[dict[str, Any]] = []
        self._last_viewers_at: float | None = None
        self._flush: asyncio.TimerHandle | None = None
        self._viewers_lock = asyncio.Lock()
        self._select_buckets: dict[str, TokenBucket] = {}
        # Microphone mode (S4): the one audio socket's claim, the closer's wake-up and the end of the session.
        self.audio_busy = False
        self.ended = asyncio.Event()
        self._wake = asyncio.Event()
        self._segments = 0

    def claim_audio(self) -> bool:
        """The session's one audio socket (§7); synchronous, so the check and the claim cannot interleave."""
        if self.audio_busy or self._shut:
            return False
        self.audio_busy = True
        return True

    def release_audio(self) -> None:
        self.audio_busy = False

    def input_lost(self) -> None:
        """The audio socket closed: `input: unavailable` (§7). Not awaited, so it also runs from a cancelled
        handler; on the input executor, so it lands after the input changes this socket already queued."""
        if not self._shut:
            try:
                self._input.submit(self.session.set_input, "unavailable")
                return
            except RuntimeError:  # shut down between the check and the submit: the session has ended
                pass

    def next_segment_id(self) -> str:
        """Microphone transcript segments, `S-1`, `S-2`, … for the whole session (across audio reconnects)."""
        self._segments += 1
        return f"S-{self._segments}"

    # ------------------------------------------------------------------ executors

    async def _run(self, executor: ThreadPoolExecutor, fn: Callable[..., Any], *args: Any) -> Any:
        if self._shut:
            return await asyncio.to_thread(fn, *args)
        return await asyncio.get_running_loop().run_in_executor(executor, functools.partial(fn, *args))

    async def call(self, fn: Callable[..., Any], *args: Any) -> Any:
        """Run one session call on the control executor (never on the event loop)."""
        return await self._run(self._control, fn, *args)

    async def call_input(self, fn: Callable[..., Any], *args: Any) -> Any:
        return await self._run(self._input, fn, *args)

    def _spawn(self, coro: Any) -> asyncio.Task:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def detach(self, fn: Callable[..., Any]) -> None:
        """Unsubscribe without awaiting, so it also runs from a cancelled socket handler (a cancelled task
        cannot await the executor; the frames queued meanwhile are dropped with the connection). Never on the
        loop: after `ended` the executors are gone and an input call may still hold the session lock, so the
        unsubscribe runs on its own short-lived thread (Lead B1, Security condition 1)."""
        if not self._shut:
            try:
                self._control.submit(self.session.unsubscribe, fn)
                return
            except RuntimeError:  # shut down between the check and the submit
                pass
        threading.Thread(target=self.session.unsubscribe, args=(fn,), name="live-detach", daemon=True).start()

    def select_allowed(self, oid: str) -> bool:
        """`/select` rate limit (§7 429 `rate_limited`): one token bucket per user (OID) in this session,
        `LIVE_SELECT_MAX_PER_S` per second with a burst of twice that, so no user's flood reaches the control
        executor or spends another user's or session's budget."""
        bucket = self._select_buckets.get(oid)
        if bucket is None:
            rate = self.settings.live_select_max_per_s
            bucket = self._select_buckets[oid] = TokenBucket(
                rate, max(1, math.floor(2 * rate)), self.clock.monotonic
            )
        return bucket.take(1)

    # ------------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        await self.call(self.session.start)
        await self._warm()
        if self.script is not None:
            self.runner = self._spawn(self._run_script())
        elif self.session.cfg.source == "microphone":
            self.runner = self._spawn(self._close_questions())
        self._timer = self._spawn(self._max_duration())

    async def _warm(self) -> None:
        """Run the warm-up off the loop; wait for it at most `WARM_UP_WAIT_S`, never fail the start."""
        if self._warm_up is None:
            return
        task = asyncio.ensure_future(asyncio.to_thread(self._warm_up))
        task.add_done_callback(_warm_up_done)
        await asyncio.wait({task}, timeout=WARM_UP_WAIT_S)

    def wake(self) -> None:
        """A microphone transcript arrived: the question closer re-reads the silence deadline."""
        self._wake.set()

    async def _close_questions(self) -> None:
        """Microphone mode's question end: close the pending analyst speech once its silence window passes
        (the scripted runner does the same between script items). Finals push the deadline out; `wake`."""
        while self.session.status != "ended":
            self._wake.clear()
            deadline = await self.call_input(self.session.next_deadline)
            if deadline is None:
                await self._wake.wait()
                continue
            sleeper = asyncio.ensure_future(self.clock.sleep_until(deadline))
            woken = asyncio.ensure_future(self._wake.wait())
            done, pending = await asyncio.wait({sleeper, woken}, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            if sleeper in done:
                try:
                    await self.call_input(self.session.answer_due)
                except Exception as exc:  # noqa: BLE001 - one failed close must not stop the input
                    log.warning("live question close failed: error=%s", type(exc).__name__)

    async def _run_script(self) -> None:
        try:
            await run_script(self.session, self.script, self.clock, call=self.call_input)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the input stops; IR can still select (status stopped)
            log.warning("live script runner failed: error=%s", type(exc).__name__)
            await self.call_input(self.session.input_finished)
        if self.session.status == "ended":
            self.finish()

    async def _max_duration(self) -> None:
        while self.session.status != "ended":
            await asyncio.sleep(MAX_DURATION_POLL_S)
            if await self.call(self.session.check_max_duration):
                self.finish()
                return

    async def stop(self) -> None:
        await self.call(self.session.stop)
        self.finish()

    def finish(self) -> None:
        """After `ended`: stop the input and the timer and release the executors. Sockets close themselves
        (1000) when they send the final `session.state`; later reads (tracker, audit) use worker threads."""
        current = asyncio.current_task()
        self.ended.set()
        for task in (self.runner, self._timer):
            if task is not None and task is not current and not task.done():
                task.cancel()
        if self._flush is not None:
            self._flush.cancel()
            self._flush = None
        if not self._shut:
            self._shut = True
            self._input.shutdown(wait=False, cancel_futures=True)
            self._control.shutdown(wait=False)

    def close(self) -> None:
        """App shutdown."""
        for task in list(self._tasks):
            task.cancel()
        self.finish()

    # ------------------------------------------------------------------ viewers and socket caps

    def refusal(self, stream: str, oid: str) -> bool:
        """True when a new socket would go over a cap (§7 "Socket caps"): checked before it is registered."""
        total = self.settings.live_max_viewers
        limit = total if stream == "ir" else total - self.settings.live_ir_reserved_viewers
        mine = sum(1 for v in self.viewers.values() if v.oid == oid)
        return len(self.viewers) >= limit or mine >= self.settings.live_max_sockets_per_user

    def register(self, name: str, role: str, stream: str, oid: str) -> Viewer:
        self._connections += 1
        viewer = Viewer(
            connection_id=f"C-{self._connections}",
            name=name,
            role=role,
            stream=stream,
            connected_at=iso_ms(self.clock.now()),
            oid=oid,
        )
        self.viewers[viewer.connection_id] = viewer
        return viewer

    def unregister(self, viewer: Viewer) -> None:
        if self.viewers.pop(viewer.connection_id, None) is not None and viewer.announced:
            self.viewers_dirty()

    def viewer_list(self) -> list[dict[str, Any]]:
        return [v.public() for v in self.viewers.values() if v.announced]

    def announce(self, viewer: Viewer) -> None:
        viewer.announced = True
        self.viewers_dirty()

    def viewers_dirty(self) -> None:
        """The first change after a quiet window is sent at once; later ones are merged into one event at the
        end of the window, and nothing is sent when the list ends up unchanged (§7, Security B1)."""
        if self._flush is not None or self._shut:
            return
        loop = asyncio.get_running_loop()
        window = self.settings.live_viewers_coalesce_ms / 1000
        wait = 0.0 if self._last_viewers_at is None else self._last_viewers_at + window - loop.time()
        if wait <= 0:
            self._flush_viewers()
        else:
            self._flush = loop.call_later(wait, self._flush_viewers)

    def _flush_viewers(self) -> None:
        self._flush = None
        if self.viewer_list() == self._last_viewers or self._shut:
            return
        self._last_viewers_at = asyncio.get_running_loop().time()
        self._spawn(self._send_viewers())

    async def _send_viewers(self) -> None:
        # Serialised and re-read at send time: the control pool has two workers, so two flushes in flight
        # could otherwise publish an older list after a newer one and leave the IR screen stale.
        async with self._viewers_lock:
            current = self.viewer_list()
            if current == self._last_viewers or self._shut:
                return
            self._last_viewers = current
            await self.call(self.session.viewers_changed, current)


def _warm_up_done(task: asyncio.Future) -> None:
    if not task.cancelled() and (exc := task.exception()) is not None:
        log.warning("live warm-up failed: error=%s", type(exc).__name__)


async def close_all(handles: dict[str, LiveHandle]) -> None:
    for handle in handles.values():
        with contextlib.suppress(Exception):
            handle.close()
