from __future__ import annotations

from nora.brainstem.scheduler import BackgroundScheduler


async def test_tasks_respect_interval_and_idle_time():
    now = [1000.0]
    sched = BackgroundScheduler(clock=lambda: now[0])
    calls = []

    async def consolidate():
        calls.append("consolidate")

    async def decay():
        calls.append("decay")

    sched.register_idle_task(consolidate, every_seconds=60, min_idle_seconds=300, name="consolidate")
    sched.register_idle_task(decay, every_seconds=3600, name="decay")
    await sched.start()

    assert await sched.run_idle_tasks(idle_seconds=10) == ["decay"]        # not quiet long enough
    assert await sched.run_idle_tasks(idle_seconds=301) == ["consolidate"]  # decay ran recently
    now[0] += 30
    assert await sched.run_idle_tasks(idle_seconds=400) == []               # consolidate interval
    now[0] += 3600
    assert await sched.run_idle_tasks(idle_seconds=4000) == ["consolidate", "decay"]


async def test_failing_task_does_not_stop_others():
    sched = BackgroundScheduler(clock=lambda: 0.0)
    ran = []

    async def boom():
        raise RuntimeError("server busy")

    async def ok():
        ran.append("ok")

    sched.register_idle_task(boom, every_seconds=1, name="boom")
    sched.register_idle_task(ok, every_seconds=1, name="ok")
    await sched.start()
    assert await sched.run_idle_tasks(idle_seconds=0) == ["ok"]
    assert ran == ["ok"]
