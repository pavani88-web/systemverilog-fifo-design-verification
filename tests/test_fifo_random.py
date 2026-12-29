"""Randomized tests RND_01..RND_06: Python-generated random stimulus.

This is seeded random testing with weighted distributions, not SystemVerilog
constrained-random. The SystemVerilog version with real `rand`/`constraint`
code is tb/tb_fifo_crv.sv.

Cycles per test come from FIFO_RANDOM_CYCLES (default 3000).
"""

import os

import cocotb

from fifo_env.env import DATA_WIDTH, DEPTH, MASK, FifoEnv

CYCLES = int(os.environ.get("FIFO_RANDOM_CYCLES", "3000"))
CORNERS = [0, MASK, int("01" * DATA_WIDTH, 2) & MASK, int("10" * DATA_WIDTH, 2) & MASK]


def random_data(env):
    """One value in four is a corner pattern, the rest are uniform."""
    return env.rng.choice(CORNERS) if env.rng.random() < 0.25 else env.data()


async def traffic(env, p_write, p_read, cycles, p_reset=0.0):
    for _ in range(cycles):
        rnd = env.rng.random
        await env.cycle(w=int(rnd() < p_write), r=int(rnd() < p_read),
                        d=random_data(env), rst_n=int(rnd() >= p_reset))


@cocotb.test()
async def rnd_01_balanced(dut):
    env = await FifoEnv.start(dut, "rnd_01_balanced")
    await traffic(env, 0.5, 0.5, CYCLES)
    await env.finish()


@cocotb.test()
async def rnd_02_write_heavy(dut):
    env = await FifoEnv.start(dut, "rnd_02_write_heavy")
    await traffic(env, 0.8, 0.3, CYCLES)
    await env.finish()


@cocotb.test()
async def rnd_03_read_heavy(dut):
    env = await FifoEnv.start(dut, "rnd_03_read_heavy")
    await traffic(env, 0.3, 0.8, CYCLES)
    await env.finish()


@cocotb.test()
async def rnd_04_burst(dut):
    """Random-length write bursts, read bursts, combined bursts and idle gaps."""
    env = await FifoEnv.start(dut, "rnd_04_burst")
    left = CYCLES
    while left > 0:
        n = min(left, env.rng.randint(1, 2 * DEPTH + 2))
        w, r = env.rng.choice([(1, 0), (0, 1), (1, 1), (0, 0)])
        for _ in range(n):
            await env.cycle(w=w, r=r, d=random_data(env))
        left -= n
    await env.finish()


@cocotb.test()
async def rnd_05_boundary(dut):
    """Hover around full, then around empty, by steering on observed occupancy."""
    env = await FifoEnv.start(dut, "rnd_05_boundary")
    out = await env.cycle()
    target_full = True
    for i in range(CYCLES):
        if i % (8 * DEPTH + 40) == 0:
            target_full = not target_full
        near = out.occupancy >= DEPTH - 1 if target_full else out.occupancy <= 1
        if near:
            w, r = env.rng.getrandbits(1), env.rng.getrandbits(1)
        else:
            w, r = int(target_full), int(not target_full)
        out = await env.cycle(w=w, r=r, d=random_data(env))
    await env.finish()


@cocotb.test()
async def rnd_06_random_resets(dut):
    env = await FifoEnv.start(dut, "rnd_06_random_resets")
    left = CYCLES
    while left > 0:      # change the traffic mix every segment, 2% reset per cycle
        n = min(left, 200)
        await traffic(env, env.rng.uniform(0.2, 0.95), env.rng.uniform(0.2, 0.95), n, p_reset=0.02)
        left -= n
    await env.finish()
